import json

from fastapi.testclient import TestClient

from context_knowledge_graph.api import create_app
from context_knowledge_graph.explorer import ExploreRequest, build_plan
from context_knowledge_graph.indexes import INDEXES, find_plan
from context_knowledge_graph.profiling import profile_discover, profile_known, stage_rows


def cursor_stage(n, ms, index="rule_entry_points_by_domain_and_dates", stage="IXSCAN"):
    return {
        "$cursor": {
            "queryPlanner": {
                "winningPlan": {
                    "stage": "FETCH",
                    "inputStage": {"stage": stage, "indexName": index},
                }
            },
            "executionStats": {
                "executionSuccess": True,
                "nReturned": n,
                "totalKeysExamined": n + 1,
                "totalDocsExamined": n,
                "executionTimeMicros": 2150,
            },
        },
        "nReturned": n,
        "executionTimeMillisEstimate": ms,
    }


KNOWN_REPORT = {
    "stages": [
        cursor_stage(5, 1),
        {"$graphLookup": {}, "nReturned": 5, "executionTimeMillisEstimate": 4},
        {"$set": {}, "nReturned": 5, "executionTimeMillisEstimate": 4},
    ]
}


class FakeCollection:
    def __init__(self, db, name):
        self.db, self.name = db, name

    def aggregate(self, pipeline, **kwargs):
        if pipeline == [{"$indexStats": {}}]:
            self.db.index_reads += 1
            used = self.db.index_reads > 1
            return [
                {"name": "rule_graph_by_id_and_dates", "accesses": {"ops": 10 if used else 0}},
                {"name": "rule_entry_points_by_domain_and_dates", "accesses": {"ops": int(used)}},
                {"name": "_id_", "accesses": {"ops": 0}},
            ]
        self.db.aggregations.append(pipeline)
        return [{"_id": f"rule-{i}"} for i in range(20)]


class FakeDb:
    def __init__(self, reports):
        self.reports = reports
        self.explained = []
        self.aggregations = []
        self.index_reads = 0

    def __getitem__(self, name):
        return FakeCollection(self, name)

    rulesSets = property(lambda self: FakeCollection(self, "rulesSets"))

    def command(self, name, query, **kwargs):
        assert name == "explain" and kwargs["verbosity"] == "executionStats"
        self.explained.append(query["pipeline"])
        return self.reports(query["pipeline"])


def test_stage_rows_turn_cumulative_estimates_into_own_time_and_report_the_index():
    rows = stage_rows(KNOWN_REPORT)
    assert [r["stage"] for r in rows] == ["$match", "$graphLookup", "$set"]
    assert [r["ownMs"] for r in rows] == [1, 3, 0]
    assert [r["docsIn"] for r in rows] == [None, 5, 5]
    assert rows[0]["indexes"] == ["rule_entry_points_by_domain_and_dates"]
    assert rows[0]["detail"] == "6 keys, 5 docs examined"
    assert rows[0]["collectionScan"] is False


def test_known_profile_explains_the_exact_pipeline_once_and_attributes_graph_lookups():
    pipeline = [{"$match": {"entryPoint": True}}, {"$graphLookup": {}}, {"$set": {}}]
    db = FakeDb(lambda _: KNOWN_REPORT)
    profile = profile_known(db, pipeline)
    assert db.explained == [pipeline]
    assert profile["method"] == "same-pipeline explain"
    assert profile["serverTotalMs"] == 2.15
    graph = next(r for r in profile["rows"] if r["stage"] == "$graphLookup")
    # The $match index belongs to the $match row, not to $graphLookup.
    assert graph["indexes"] == ["rule_graph_by_id_and_dates"]
    assert "10 index lookups" in graph["detail"]


def test_discover_profile_explains_branches_and_post_fusion_stages_separately(repo):
    plan = build_plan(
        ExploreRequest(chapter="discover", case_id="oopm", profile="terminology_rrf"),
        [repo.db.claims.find_one({"_id": "demo-claim-prior"})],
        3021,
    )
    pipeline = plan["pipeline"]

    def reports(explained):
        first = next(iter(explained[0]))
        if first == "$search":
            return {
                "stages": [
                    {
                        "$_internalSearchIdLookup": {"totalDocsExamined": 25},
                        "nReturned": 25,
                        "executionTimeMillisEstimate": 150,
                    },
                ]
            }
        if first == "$vectorSearch":
            return {
                "stages": [
                    {"$vectorSearch": {}, "nReturned": 30, "executionTimeMillisEstimate": 120}
                ]
            }
        return {
            "stages": [
                cursor_stage(20, 1, index="_id_"),
                {"$set": {}, "nReturned": 20, "executionTimeMillisEstimate": 1},
                {"$sort": {}, "nReturned": 10, "executionTimeMillisEstimate": 1},
                {"$rerank": {}, "nReturned": 3, "executionTimeMillisEstimate": 80},
                {"$set": {}, "nReturned": 3, "executionTimeMillisEstimate": 80},
                {"$limit": 3, "nReturned": 3, "executionTimeMillisEstimate": 80},
                {"$graphLookup": {}, "nReturned": 3, "executionTimeMillisEstimate": 83},
                {"$set": {}, "nReturned": 3, "executionTimeMillisEstimate": 83},
            ]
        }

    db = FakeDb(reports)
    profile = profile_discover(db, pipeline)
    assert profile["method"] == "component explains"
    assert len(db.explained) == 3
    # The fused-order query stops before hybridRank, so it never includes $rerank.
    assert not any("$rerank" in stage for stage in db.aggregations[0])
    post = db.explained[2]
    assert post[0] == {"$match": {"_id": {"$in": [f"rule-{i}" for i in range(20)]}}}
    assert any("$rerank" in stage for stage in post)
    stages = [r["stage"] for r in profile["rows"]]
    assert stages[0].startswith("$search") and stages[1].startswith("$vectorSearch")
    assert stages[2].startswith("$rankFusion") and profile["rows"][2]["ownMs"] is None
    assert stages[3:] == ["$limit", "$rerank", "$set", "$limit", "$graphLookup", "$set"]
    rerank = next(r for r in profile["rows"] if r["stage"] == "$rerank")
    assert rerank["ownMs"] == 79
    # The hidden feed stages' time (1 ms) is excluded; $limit adds 0.
    assert profile["serverTotalMs"] == 150 + 120 + 79 + 3


def test_find_plan_flags_collection_scans_and_in_memory_sorts():
    scan = find_plan(
        {
            "queryPlanner": {"winningPlan": {"stage": "SORT", "inputStage": {"stage": "COLLSCAN"}}},
            "executionStats": {"nReturned": 7, "totalKeysExamined": 0, "totalDocsExamined": 3021},
        }
    )
    assert scan["collectionScan"] and scan["inMemorySort"] and scan["indexes"] == []
    express = find_plan(
        {
            "queryPlanner": {
                "winningPlan": {"stage": "EXPRESS_IXSCAN", "indexName": "ux_claim_ref"}
            },
            "executionStats": {"nReturned": 1, "totalKeysExamined": 1, "totalDocsExamined": 1},
        }
    )
    assert express["plan"] == ["EXPRESS_IXSCAN(ux_claim_ref)"]
    assert not express["collectionScan"] and express["indexes"] == ["ux_claim_ref"]


def test_index_specs_cover_every_studio_lookup():
    names = [spec["name"] for spec in INDEXES]
    assert len(names) == len(set(names))
    by_name = {spec["name"]: spec for spec in INDEXES}
    assert by_name["ux_claim_ref"]["options"] == {"unique": True}
    assert by_name["rule_strategies_by_dates"]["options"]["partialFilterExpression"] == {
        "purpose": "traversal-strategy"
    }
    assert by_name["rule_entry_points_by_name"]["keys"] == [("entryPoint", 1), ("ruleName", 1)]


def test_pipelines_avoid_in_memory_sorts_and_record_hybrid_rank(repo):
    claims = [repo.db.claims.find_one({"_id": "demo-claim-prior"})]
    known = build_plan(ExploreRequest(), claims, 3021)["pipeline"]
    assert not any("$sort" in stage for stage in known)
    discover = build_plan(ExploreRequest(chapter="discover"), claims, 3021)["pipeline"]
    keys = [next(iter(stage)) for stage in discover]
    window = discover[keys.index("$setWindowFields")]["$setWindowFields"]
    assert window["output"] == {"hybridRank": {"$documentNumber": {}}}
    assert keys.index("$setWindowFields") < keys.index("$rerank")


def test_ui_runs_skip_the_duplicate_timing_explain(repo, settings, monkeypatch):
    explains = []

    async def prepare(repo, body):
        return build_plan(body, [repo.db.claims.find_one({"_id": "demo-claim-prior"})], 3021)

    monkeypatch.setattr("context_knowledge_graph.explorer.prepare", prepare)
    monkeypatch.setattr(
        type(repo.db.rulesSets), "aggregate", lambda *a, **k: [{"_id": "v", "ruleId": "r"}]
    )
    monkeypatch.setattr(type(repo.db), "command", lambda *a, **k: explains.append(a) or {})
    with TestClient(create_app(settings, repo)) as client:
        response = client.post(
            "/api/explorer/run",
            json={"chapter": "known", "execution_mode": "single", "server_timing": False},
        )
    events = [json.loads(line) for line in response.text.splitlines()]
    assert explains == []
    assert next(e for e in events if e["kind"] == "complete")["explainCalls"] == 0


def test_profile_endpoint_routes_by_chapter(repo, settings, monkeypatch):
    calls = []

    async def prepare(repo, body):
        return {"pipeline": [{"$match": {}}]}

    monkeypatch.setattr("context_knowledge_graph.explorer.prepare", prepare)
    monkeypatch.setattr(
        "context_knowledge_graph.explorer.profile_known",
        lambda db, p: calls.append("known") or {"method": "same-pipeline explain", "rows": []},
    )
    monkeypatch.setattr(
        "context_knowledge_graph.explorer.profile_discover",
        lambda db, p: calls.append("discover") or {"method": "component explains", "rows": []},
    )
    with TestClient(create_app(settings, repo)) as client:
        assert client.post("/api/explorer/profile", json={"chapter": "known"}).status_code == 200
        assert client.post("/api/explorer/profile", json={"chapter": "discover"}).status_code == 200
    assert calls == ["known", "discover"]
