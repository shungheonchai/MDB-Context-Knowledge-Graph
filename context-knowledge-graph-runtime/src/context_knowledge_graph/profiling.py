"""Per-stage latency for the Studio pipelines, read from explain executionStats.

Each aggregation stage in an executionStats explain reports `executionTimeMillisEstimate`
cumulatively (it includes the stages before it), so a stage's own time is the difference
from the previous stage. Estimates have millisecond resolution.

Chapter 1 is profiled with one explain of the exact pipeline the run executed.
Chapter 2 cannot be: on Atlas 9.0.9 an executionStats explain of a two-input $rankFusion
fails, so its branches and the post-fusion stages are explained separately.
"""

from .indexes import summarize_plan
from .timing import explain_timing

STAGE_LABELS = {
    "$cursor": "$match",
    "$graphLookup": "$graphLookup",
    "$set": "$set",
    "$limit": "$limit",
    "$rerank": "$rerank",
    "$setWindowFields": "$setWindowFields",
    "$vectorSearch": "$vectorSearch",
}
# Internal stages mongod reports for a $search; folded into one row.
SEARCH_INTERNALS = {
    "$_internalDocumentResultsAndMetadata",
    "$replaceRoot",
    "$_internalSearchIdLookup",
}


def stage_name(entry):
    return next(key for key in entry if key.startswith("$"))


def index_ops(db, collection):
    return {
        row["name"]: row["accesses"]["ops"]
        for row in db[collection].aggregate([{"$indexStats": {}}])
    }


def ops_delta(before, after):
    return {
        name: after[name] - before.get(name, 0)
        for name in after
        if after[name] - before.get(name, 0) > 0
    }


def explain(db, collection, pipeline):
    return db.command(
        "explain",
        {"aggregate": collection, "pipeline": pipeline, "cursor": {}, "maxTimeMS": 45000},
        verbosity="executionStats",
    )


def stage_rows(report, *, skip=0, source="same-pipeline explain"):
    """One row per reported stage; the first `skip` stages feed the profile but are hidden."""
    rows, previous, docs_in = [], 0, None
    for position, entry in enumerate(report.get("stages", [])):
        name = stage_name(entry)
        cumulative = entry.get("executionTimeMillisEstimate") or 0
        own = max(0, cumulative - previous)
        previous = cumulative
        returned = entry.get("nReturned")
        if position < skip:
            docs_in = returned
            continue
        row = {
            "stage": STAGE_LABELS.get(name, name),
            "docsIn": docs_in,
            "docsOut": returned,
            "ownMs": own,
            "cumulativeMs": cumulative,
            "indexes": [],
            "detail": "",
            "source": source,
        }
        if name == "$cursor":
            body = entry["$cursor"]
            plan = summarize_plan(
                body.get("queryPlanner", {}).get("winningPlan", {}), body.get("executionStats", {})
            )
            row.update(
                indexes=plan["indexes"],
                plan=plan["plan"],
                detail=f"{plan['keysExamined']} keys, {plan['docsExamined']} docs examined",
                collectionScan=plan["collectionScan"],
            )
        rows.append(row)
        docs_in = returned
    return rows


def search_branch(report, label, index, source):
    """Collapse a $search or $vectorSearch branch explain into one row."""
    stages = report.get("stages", [])
    total = max((s.get("executionTimeMillisEstimate") or 0 for s in stages), default=0)
    returned = stages[-1].get("nReturned") if stages else None
    lookup = next(
        (s["$_internalSearchIdLookup"] for s in stages if "$_internalSearchIdLookup" in s), {}
    )
    return {
        "stage": label,
        "docsIn": None,
        "docsOut": returned,
        "ownMs": total,
        "cumulativeMs": total,
        "indexes": [index],
        "detail": f"{lookup.get('totalDocsExamined', returned)} documents fetched by _id",
        "source": source,
    }


def profile_known(db, pipeline):
    before = index_ops(db, "rulesSets")
    report = explain(db, "rulesSets", pipeline)
    used = ops_delta(before, index_ops(db, "rulesSets"))
    rows = stage_rows(report)
    cursor_indexes = {i for row in rows for i in row["indexes"]}
    for row in rows:
        if row["stage"] == "$graphLookup":
            lookups = {k: v for k, v in used.items() if k not in cursor_indexes}
            row["indexes"] = sorted(lookups)
            row["detail"] = (
                ", ".join(f"{v} index lookups" for v in lookups.values()) or "no index lookups"
            )
    timing = explain_timing(report)
    return {
        "method": "same-pipeline explain",
        "note": "One executionStats explain of the exact pipeline the run executed.",
        "rows": rows,
        "serverTotalMs": timing["elapsedMs"],
        "indexOps": used,
    }


def profile_discover(db, pipeline):
    fusion = pipeline[0]["$rankFusion"]
    branches = fusion["input"]["pipelines"]
    lexical_index = branches["lexical"][0]["$search"]["index"]
    vector = branches["vector"][0]["$vectorSearch"]
    rows = [
        search_branch(
            explain(db, "rulesSets", branches["lexical"]),
            "$search (lexical branch)",
            lexical_index,
            "branch explain",
        ),
        search_branch(
            explain(db, "rulesSets", branches["vector"]),
            "$vectorSearch (vector branch, embeds the question)",
            vector["index"],
            "branch explain",
        ),
    ]
    # The fused candidate order, so the post-fusion stages see the same 20 documents.
    window = next(i for i, stage in enumerate(pipeline) if "$setWindowFields" in stage)
    fused = [
        row["_id"]
        for row in db.rulesSets.aggregate(
            [*pipeline[:window], {"$project": {"_id": 1}}], maxTimeMS=45000
        )
    ]
    rows.append(
        {
            "stage": "$rankFusion merge → $limit → $setWindowFields",
            "docsIn": sum(r["docsOut"] or 0 for r in rows),
            "docsOut": len(fused),
            "ownMs": None,
            "cumulativeMs": None,
            "indexes": [],
            "detail": "reciprocal rank fusion in memory; not reported separately",
            "source": "not measurable",
        }
    )
    feed = [
        {"$match": {"_id": {"$in": fused}}},
        {"$set": {"hybridRank": {"$add": [{"$indexOfArray": [fused, "$_id"]}, 1]}}},
        {"$sort": {"hybridRank": 1}},
    ]
    before = index_ops(db, "rulesSets")
    report = explain(db, "rulesSets", feed + pipeline[window + 1 :])
    used = ops_delta(before, index_ops(db, "rulesSets"))
    # The feed becomes $cursor + $set + $sort in explain output. The optimizer folds the
    # pipeline's first $limit into that $sort (top-k), so hide two stages and show the
    # $sort row as the $limit it absorbed.
    post = stage_rows(report, skip=2, source="post-fusion explain")
    if post and post[0]["stage"] == "$sort":
        post[0]["stage"] = "$limit"
        post[0]["detail"] = "top fused candidates passed on"
    for row in post:
        if row["stage"] == "$graphLookup":
            lookups = {k: v for k, v in used.items() if k != "_id_"}
            row["indexes"] = sorted(lookups)
            row["detail"] = (
                ", ".join(f"{v} index lookups" for v in lookups.values()) or "no index lookups"
            )
        if row["stage"] == "$rerank":
            row["detail"] = "Voyage rerank-2.5 model call"
    rows.extend(post)
    return {
        "method": "component explains",
        "note": "Atlas 9.0.9 cannot explain a two-input $rankFusion in one pass, so each branch "
        "and the stages after fusion were explained separately on the same inputs.",
        "rows": rows,
        "serverTotalMs": sum(r["ownMs"] or 0 for r in rows),
        "indexOps": used,
    }
