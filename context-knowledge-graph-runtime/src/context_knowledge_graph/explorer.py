"""Read-only, stage-by-stage Atlas rule retrieval workbench."""

import asyncio
import json
import logging
import time
from copy import deepcopy
from datetime import UTC, datetime
from typing import Literal

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .indexes import find_plan
from .profiling import profile_discover, profile_known
from .repository import plain
from .retrieval import CASES, PROFILES, make_pipeline, shell
from .timing import measure_server_timing

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/explorer")


class ExploreRequest(BaseModel):
    chapter: Literal["known", "discover"] = "known"
    case_id: Literal["oopm", "charge25"] = "charge25"
    question: str = Field(default="Why was I charged $25?", min_length=1, max_length=2000)
    profile: Literal["balanced_rrf", "terminology_rrf", "context_rrf"] = "context_rrf"
    domain: Literal["Pricing", "Plan", "Member", "Drug", "Prior auth"] = "Pricing"
    as_of: str = Field(default="2026-10-15", pattern=r"^\d{4}-\d{2}-\d{2}$")
    max_depth: int = Field(default=5, ge=0, le=7)
    rerank: bool = True
    execution_mode: Literal["preview", "single"] = "preview"
    vector_mode: Literal["exact", "ann"] = "exact"
    num_candidates: int = Field(default=1000, ge=50, le=10000)
    # The Studio UI turns this off because /profile measures the same pipeline per stage.
    server_timing: bool = True


def interval(date):
    return {"effStartDate": {"$lte": date}, "effEndDate": {"$gt": date}}


def entry_filter(domain, date):
    """Served by rule_entry_points_by_domain_and_dates (equality fields, then the date range)."""
    return {"ruleDomain": domain, "entryPoint": True, **interval(date)}


def graph_stages(date, depth):
    return [
        {
            "$graphLookup": {
                "from": "rulesSets",
                "startWith": "$ruleId",
                "connectFromField": "relationships.targetRuleId",
                "connectToField": "ruleId",
                "as": "ruleGraph",
                "maxDepth": depth,
                "depthField": "depth",
                "restrictSearchWithMatch": interval(date),
            }
        },
        {
            "$set": {
                "ruleGraph": {
                    "$sortArray": {"input": "$ruleGraph", "sortBy": {"depth": 1, "ruleName": 1}}
                }
            }
        },
    ]


def describe_stage(key, label, why, input_text, output_text, pipeline, note=""):
    return {
        "id": key,
        "label": label,
        "why": why,
        "input": input_text,
        "output": output_text,
        "pipeline": pipeline,
        "compass": shell(pipeline),
        "note": note,
    }


def build_plan(body, claims, count):
    try:
        date = datetime.fromisoformat(body.as_of).replace(tzinfo=UTC)
    except ValueError as exc:
        raise ValueError("Choose a valid rule effective date") from exc
    case = next(c for c in CASES if c["id"] == body.case_id) | {"question": body.question}
    stages, config = [], {}
    if body.chapter == "known":
        pipeline = [{"$match": entry_filter(body.domain, date)}]
        stages.append(
            describe_stage(
                "match",
                "$match",
                "Discover all designated entry points for the selected domain and effective date. No rule ID is supplied. This deterministic domain filter does not interpret the question; hybrid search adds question-specific selection in the next chapter.",
                "Selected rule domain + entryPoint flag + effective date",
                "All applicable domain entry-point versions",
                deepcopy(pipeline),
            )
        )
    else:
        contextual_claims = deepcopy(claims)
        for claim in contextual_claims:
            claim["serviceDate"] = date
        prepared, config = make_pipeline(
            case,
            contextual_claims,
            body.profile,
            count,
            vector_mode=body.vector_mode,
            num_candidates=body.num_candidates,
        )
        pipeline = [
            prepared[0],
            {"$limit": 20},
            {
                "$set": {
                    "fusionDetails": {"$meta": "scoreDetails"},
                    "fusionScore": {"$meta": "score"},
                }
            },
            # Record each candidate's fused position so the final seeds can show
            # "hybrid #x -> reranked #y" from a single execution.
            {
                "$setWindowFields": {
                    "sortBy": {"fusionScore": -1},
                    "output": {"hybridRank": {"$documentNumber": {}}},
                }
            },
        ]
        stages.append(
            describe_stage(
                "hybrid",
                "Hybrid search",
                "Combine precise terminology and semantic meaning. The selected profile controls glossary expansion and field boosts; reciprocal rank fusion combines both rankings at equal weights.",
                "Question + optional recorded claim context",
                "Up to 20 candidate rules and lexical/vector contributions",
                deepcopy(pipeline),
                "Both retrieval branches prefilter purpose and effective dates. Filtered exact vector search is the baseline; ANN is an optional recall/latency comparison, not an accuracy guarantee.",
            )
        )
        if body.rerank:
            pipeline += [
                {"$limit": 10},
                {
                    "$rerank": {
                        "query": {"text": config["retrievalText"]},
                        "path": ["ruleName", "ruleDataText"],
                        "numDocsToRerank": 10,
                        "model": "rerank-2.5",
                    }
                },
                {"$set": {"rerankScore": {"$meta": "score"}}},
                {"$limit": 3},
            ]
            stages.append(
                describe_stage(
                    "rerank",
                    "$rerank",
                    "Rerank the first ten hybrid candidates against the question, preserve the fusion score, then retain the top three seeds. Neither score establishes that a rule applied to the claim.",
                    "First 10 of the up to 20 hybrid candidates",
                    "Up to 3 reranked seeds + before/after scores",
                    deepcopy(pipeline),
                )
            )
        else:
            pipeline += [{"$limit": 3}]
    pipeline += graph_stages(date, body.max_depth)
    stages.append(
        describe_stage(
            "graph",
            "$graphLookup",
            "Follow explicit, versioned relationships to collect dependencies whose wording may never match the question. Keep cross-domain evidence and relationship types. Depth is distance, not execution priority.",
            "Selected seeds + relationships.targetRuleId",
            "Rule documents connected by declared relationships",
            deepcopy(pipeline),
            "Candidate seeds are not required to have entryPoint=true in discovery mode, so Member concepts remain discoverable. Apply an execution-routing policy separately."
            if body.chapter == "discover"
            else "The seed is depth 0. After every reachable node is found, increasing maxDepth does not add nodes.",
        )
    )
    facts = [
        {
            "claimId": c["_id"],
            "serviceDate": plain(c.get("serviceDate")),
            "memberPaidCents": c.get("adjudication", {}).get("memberPaidCents"),
            "components": c.get("adjudication", {}).get("components", {}),
            "recordedRuleId": c.get("adjudication", {}).get("ruleId"),
            "planRef": c.get("planRef"),
        }
        for c in claims
    ]
    return {
        "chapter": body.chapter,
        "question": body.question,
        "asOf": date.isoformat(),
        "profile": body.profile,
        "stages": stages,
        "pipeline": pipeline,
        "compass": shell(pipeline),
        "queryConfig": config,
        "claimFacts": facts,
        "candidateScope": "Curated traversal-strategy documents; effective-dated versions; no evaluator data",
        "executionMode": body.execution_mode,
        "executionNote": (
            "Entry-point runs display MongoDB operation timing from an additional executionStats explain for each query. It excludes the local app network hop; result-query app time is shown separately. Prefix timings include upstream work. "
            if body.chapter == "known"
            else ""
        )
        + (
            "Single-pass execution runs the full aggregation once. Only final results are materialized; earlier stages remain inspectable definitions. Elapsed time covers the whole pipeline, not graph-only time."
            if body.execution_mode == "single"
            else "Each stage preview executes its cumulative pipeline prefix independently. Preview times include repeated upstream work and are not additive stage timings."
        ),
    }


STRATEGY_SCOPE = {"purpose": "traversal-strategy"}
FEE_CAP_RULE = "467618533fe0438a98b1dde4"
MAC_RULE = "467618533fe0438a98b1dde8"


def parse_day(text):
    try:
        return datetime.fromisoformat(text).replace(tzinfo=UTC)
    except (TypeError, ValueError):
        raise ValueError("Use a YYYY-MM-DD date") from None


def object_id(text):
    if not ObjectId.is_valid(text):
        raise ValueError("Unknown rule id")
    return ObjectId(text)


def catalog(repo):
    collection = repo.db.rulesSets
    entry = list(
        collection.find(
            {"entryPoint": True},
            {"ruleId": 1, "ruleName": 1, "ruleDomain": 1, "version": 1},
        ).sort("ruleName", 1)
    )  # rule_entry_points_by_name supplies the order
    indexes = [
        {
            "name": i["name"],
            "type": i.get("type"),
            "status": i.get("status"),
            "queryable": i.get("queryable", False),
        }
        for i in collection.list_search_indexes()
    ]
    stored = list(
        repo.db.rule_strategies.find(
            {}, {"claimRef": 1, "status": 1, "nodes": {"$size": "$nodes"}}
        ).sort("claimRef", 1)
    )
    case_claims = [claim for case in CASES for claim in case["claim_ids"]]
    return plain(
        {
            "database": repo.db.name,
            "collection": "rulesSets",
            "totalRules": collection.estimated_document_count(),
            "curatedRules": collection.count_documents(STRATEGY_SCOPE),
            "entryPoints": entry,
            "indexes": indexes,
            "cases": CASES,
            "profiles": PROFILES,
            "featuredRules": {"feeCap": FEE_CAP_RULE, "mac": MAC_RULE},
            "contextClaims": [
                {"claimId": s["claimRef"], "status": s.get("status"), "rules": s["nodes"]}
                for s in stored
            ]
            + [{"claimId": c, "status": None, "rules": 0} for c in case_claims],
        }
    )


def map_filter(date):
    """Each $or branch has its own partial index: rule_strategies_by_dates, rule_entry_points_by_name."""
    return {"$or": [{**STRATEGY_SCOPE, **interval(date)}, {"entryPoint": True, **interval(date)}]}


def rule_map(repo, date):
    """Curated rules and entry points in force on the date, with declared links (the map)."""
    collection = repo.db.rulesSets
    started = time.perf_counter()
    docs = list(
        collection.find(
            map_filter(date),
            {
                "ruleId": 1,
                "ruleName": 1,
                "ruleDomain": 1,
                "ruleType": 1,
                "version": 1,
                "entryPoint": 1,
                "effStartDate": 1,
                "effEndDate": 1,
                "relationships": 1,
            },
        )
    )
    counts = {
        row["_id"]: row["n"]
        for row in collection.aggregate(
            [
                {"$match": {"ruleId": {"$in": [d["ruleId"] for d in docs]}}},
                {"$group": {"_id": "$ruleId", "n": {"$sum": 1}}},
            ]
        )
    }
    elapsed = round((time.perf_counter() - started) * 1000)
    in_force = {d["ruleId"] for d in docs}
    nodes = [
        {
            "id": str(d["ruleId"]),
            "name": d["ruleName"],
            "domain": d["ruleDomain"],
            "ruleType": d.get("ruleType"),
            "version": d.get("version"),
            "versions": counts.get(d["ruleId"], 1),
            "entryPoint": bool(d.get("entryPoint")),
            "effStartDate": d["effStartDate"],
            "effEndDate": d["effEndDate"],
        }
        for d in sorted(docs, key=lambda d: d["ruleName"])
    ]
    links = [
        {"source": str(d["ruleId"]), "target": str(r["targetRuleId"]), "type": r["relationship"]}
        for d in docs
        for r in d.get("relationships", [])
        if r["targetRuleId"] in in_force
    ]
    return plain({"asOf": date, "nodes": nodes, "links": links, "elapsedMs": elapsed})


def rule_versions(repo, rule_id):
    """All effective-dated versions of one rule, oldest first, with link target names."""
    # Versions never overlap, so effEndDate order equals effStartDate order and follows
    # rule_graph_by_id_and_dates without an in-memory sort.
    docs = list(repo.db.rulesSets.find({"ruleId": rule_id}).sort("effEndDate", 1))
    if not docs:
        raise LookupError("Unknown rule")
    targets = {r["targetRuleId"] for d in docs for r in d.get("relationships", [])}
    names = {
        t["ruleId"]: t["ruleName"]
        for t in repo.db.rulesSets.find(
            {"ruleId": {"$in": list(targets)}}, {"ruleId": 1, "ruleName": 1}
        )
    }
    for doc in docs:
        for link in doc.get("relationships", []):
            link["targetName"] = names.get(link["targetRuleId"])
    return plain(
        {
            "ruleId": rule_id,
            "ruleName": docs[-1]["ruleName"],
            "domain": docs[-1].get("ruleDomain"),
            "versions": docs,
        }
    )


def stored_context(repo, claim_id):
    """CAG: exact-key lookup of a claim's stored investigation context. No search, no traversal."""
    query = {"claimRef": claim_id}
    projection = {
        "claimRef": 1,
        "strategyId": 1,
        "status": 1,
        "entryRuleIds": 1,
        "nodes.ruleId": 1,
        "nodes.ruleName": 1,
        "nodes.version": 1,
        "edges": 1,
        "investigationOrder": 1,
        "evidenceRequirements": 1,
        "blockers": 1,
        "executionStatus": 1,
    }
    started = time.perf_counter()
    doc = repo.db.rule_strategies.find_one(query, projection)
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    plan = None
    try:
        plan = find_plan(
            repo.db.command(
                "explain",
                {"find": "rule_strategies", "filter": query, "projection": projection, "limit": 1},
                verbosity="executionStats",
            )
        )
    except Exception as exc:
        log.warning("Context explain unavailable: %s", type(exc).__name__)
    claim = repo.db.claims.find_one(
        {"_id": claim_id, "provenance.synthetic": True},
        {"serviceDate": 1, "status": 1, "adjudication.memberPaidCents": 1},
    )
    return plain(
        {
            "claimId": claim_id,
            "claimFound": claim is not None,
            "claim": claim,
            "hit": doc is not None,
            "context": doc,
            "query": f"db.rule_strategies.findOne({{ claimRef: {json.dumps(claim_id)} }})",
            "elapsedMs": elapsed,
            "plan": plan,
        }
    )


async def prepare(repo, body):
    case = next(c for c in CASES if c["id"] == body.case_id)
    claims = await asyncio.to_thread(
        lambda: [
            repo.db.claims.find_one({"_id": key, "provenance.synthetic": True})
            for key in case["claim_ids"]
        ]
    )
    if not all(claims):
        raise ValueError("Selected synthetic demo claims are unavailable")
    count = await asyncio.to_thread(repo.db.rulesSets.estimated_document_count)
    return build_plan(body, claims, count)


@router.get("/catalog")
async def get_catalog(request: Request):
    try:
        return await asyncio.to_thread(catalog, request.app.state.repo)
    except Exception as exc:
        log.warning("Explorer catalog: %s", type(exc).__name__)
        raise HTTPException(
            503, "Atlas rule catalog is unavailable. Check the connection."
        ) from None


@router.get("/map")
async def get_map(request: Request, as_of: str = "2026-10-15"):
    try:
        date = parse_day(as_of)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    try:
        return await asyncio.to_thread(rule_map, request.app.state.repo, date)
    except Exception as exc:
        log.warning("Explorer map: %s", type(exc).__name__)
        raise HTTPException(503, "Atlas rule map is unavailable. Check the connection.") from None


@router.get("/map/plan")
async def get_map_plan(request: Request, as_of: str = "2026-10-15"):
    try:
        date = parse_day(as_of)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    try:
        report = await asyncio.to_thread(
            request.app.state.repo.db.command,
            "explain",
            {"find": "rulesSets", "filter": map_filter(date)},
            verbosity="executionStats",
        )
    except Exception as exc:
        log.warning("Explorer map plan: %s", type(exc).__name__)
        raise HTTPException(503, "Query plan is unavailable. Check the connection.") from None
    return plain(
        {
            "asOf": date,
            "filter": shell(map_filter(date)),
            **find_plan(report),
        }
    )


@router.post("/profile")
async def get_profile(body: ExploreRequest, request: Request):
    """Per-stage latency for the pipeline a run executed (see profiling.py for method)."""
    if request.app.state.capacity.locked():
        raise HTTPException(429, "Another set of demonstrations is running. Retry shortly.")
    try:
        plan = await prepare(request.app.state.repo, body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    profiler = profile_known if body.chapter == "known" else profile_discover
    try:
        async with request.app.state.capacity:
            result = await asyncio.to_thread(profiler, request.app.state.repo.db, plan["pipeline"])
    except Exception as exc:
        log.warning("Explorer profile: %s", type(exc).__name__)
        raise HTTPException(
            503, "Stage timings are unavailable. The results above are unaffected."
        ) from None
    return plain(result)


@router.get("/rules/{rule_id}/versions")
async def get_rule_versions(rule_id: str, request: Request):
    try:
        return await asyncio.to_thread(rule_versions, request.app.state.repo, object_id(rule_id))
    except (ValueError, LookupError):
        raise HTTPException(404, "Unknown rule") from None


@router.get("/context/{claim_id}")
async def get_stored_context(claim_id: str, request: Request):
    if not 1 <= len(claim_id) <= 150:
        raise HTTPException(400, "Unknown claim")
    try:
        return await asyncio.to_thread(stored_context, request.app.state.repo, claim_id)
    except Exception as exc:
        log.warning("Explorer context: %s", type(exc).__name__)
        raise HTTPException(503, "Stored context is unavailable. Check the connection.") from None


@router.post("/prepare")
async def get_plan(body: ExploreRequest, request: Request):
    try:
        return plain(await prepare(request.app.state.repo, body))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/run")
async def run_plan(body: ExploreRequest, request: Request):
    if request.app.state.capacity.locked():
        raise HTTPException(429, "Another set of demonstrations is running. Retry shortly.")
    try:
        plan = await prepare(request.app.state.repo, body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None

    async def stream():
        async with request.app.state.capacity:
            yield json.dumps({"kind": "plan", "plan": plain(plan)}) + "\n"
            results = []
            run_started = time.perf_counter()
            single = body.execution_mode == "single"
            if single:
                for stage in plan["stages"][:-1]:
                    yield (
                        json.dumps({"kind": "stage", "id": stage["id"], "status": "included"})
                        + "\n"
                    )
            execution_stages = plan["stages"][-1:] if single else plan["stages"]
            for stage in execution_stages:
                yield json.dumps({"kind": "stage", "id": stage["id"], "status": "running"}) + "\n"
                started = time.perf_counter()
                try:
                    rows = await asyncio.to_thread(
                        lambda: list(
                            request.app.state.repo.db.rulesSets.aggregate(
                                stage["pipeline"], maxTimeMS=45000
                            )
                        )
                    )
                    if stage["id"] == "match" or (single and body.chapter == "known"):
                        rule_ids = [str(row["ruleId"]) for row in rows]
                        if len(rule_ids) != len(set(rule_ids)):
                            raise ValueError("Overlapping effective entry-point versions")
                    nodes = {str(n["_id"]) for row in rows for n in row.get("ruleGraph", [])}
                    result_rows = plain(rows)
                    # Preserve the observed result-query latency before running the
                    # independent timing explain, so the two measurements stay separate.
                    app_elapsed_ms = round((time.perf_counter() - started) * 1000)
                    server_timing = None
                    if body.chapter == "known" and body.server_timing:
                        try:
                            server_timing = await asyncio.to_thread(
                                measure_server_timing, request.app.state.repo.db, stage["pipeline"]
                            )
                        except Exception as exc:
                            log.warning("Server timing unavailable: %s", type(exc).__name__)
                            server_timing = {"status": "unavailable", "elapsedMs": None}
                    event = {
                        "kind": "stage",
                        "id": stage["id"],
                        "status": "completed",
                        "rows": result_rows,
                        "count": len(rows),
                        "graphNodes": len(nodes),
                        "elapsedMs": app_elapsed_ms,
                        "serverTiming": server_timing,
                        "timingScope": "full-pipeline" if single else "cumulative-prefix",
                    }
                    results.append(event)
                    yield json.dumps(event) + "\n"
                except Exception as exc:
                    log.warning("Explorer stage %s: %s", stage["id"], type(exc).__name__)
                    message = (
                        "Native reranking failed. Check Atlas Native Reranking settings or turn off reranking to compare the hybrid baseline."
                        if stage["id"] == "rerank"
                        else "Atlas could not execute the pipeline. Check Search index readiness, native reranking settings, and server logs."
                    )
                    if isinstance(exc, ValueError):
                        message = str(exc)
                    yield (
                        json.dumps(
                            {
                                "kind": "stage",
                                "id": stage["id"],
                                "status": "failed",
                                "message": message,
                            }
                        )
                        + "\n"
                    )
                    return
            final = results[-1]
            yield (
                json.dumps(
                    {
                        "kind": "complete",
                        "summary": f"Retrieved {final['count']} seed document(s) and {final['graphNodes']} unique connected rule versions. These are candidate evidence, not a replay of adjudication. "
                        + (
                            "One full aggregation; no separate intermediate previews."
                            if single
                            else "Independent cumulative previews; upstream stages execute repeatedly."
                        ),
                        "aggregationCalls": len(execution_stages),
                        "explainCalls": len(execution_stages)
                        if body.chapter == "known" and body.server_timing
                        else 0,
                        "elapsedMs": round((time.perf_counter() - run_started) * 1000),
                    }
                )
                + "\n"
            )

    return StreamingResponse(
        stream(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"}
    )
