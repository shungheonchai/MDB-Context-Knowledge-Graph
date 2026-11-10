import json

import pytest
from fastapi.testclient import TestClient
from pymongo.errors import OperationFailure

from context_knowledge_graph.api import create_app
from context_knowledge_graph.explorer import build_plan
from context_knowledge_graph.memory import OptionalMemory
from context_knowledge_graph.timing import explain_timing


def test_operation_counter_uses_microseconds_instead_of_rounded_milliseconds():
    result = explain_timing(
        {
            "executionStats": {
                "executionSuccess": True,
                "executionTimeMicros": 516,
                "executionTimeMillis": 0,
            }
        }
    )
    assert result["elapsedMs"] == 0.516
    assert result["resolution"] == "microseconds"
    assert result["source"] == "executionStats.executionTimeMicros"


def test_completed_cursor_operation_counter_does_not_sum_stage_estimates():
    result = explain_timing(
        {
            "stages": [
                {
                    "$cursor": {
                        "executionStats": {"executionSuccess": True, "executionTimeMicros": 195480}
                    },
                    "executionTimeMillisEstimate": 6,
                },
                {"$set": {}, "executionTimeMillisEstimate": 183},
            ]
        }
    )
    assert result["elapsedMs"] == 195.48
    assert result["scope"] == "server-operation"
    assert result["source"] == "stages[0].$cursor.executionStats.executionTimeMicros"


@pytest.mark.parametrize(
    "report",
    [
        {"stages": [{"$graphLookup": {}, "executionTimeMillisEstimate": 42}]},
        {"executionStats": {"executionSuccess": False, "executionTimeMillis": 2}},
        {"executionStats": {"executionSuccess": True, "executionTimeMicros": -1}},
        {"executionStats": {"executionSuccess": True, "executionTimeMicros": True}},
        {"executionStats": {"executionSuccess": True, "executionTimeMicros": float("nan")}},
        {
            "shards": {"shard-a": {}},
            "executionStats": {"executionSuccess": True, "executionTimeMillis": 5},
        },
    ],
)
def test_unusable_metrics_are_unavailable_instead_of_becoming_false_server_times(report):
    assert explain_timing(report) == {"status": "unavailable", "elapsedMs": None}


def test_millisecond_only_server_retains_its_reported_resolution():
    result = explain_timing(
        {"executionStats": {"executionSuccess": True, "executionTimeMillis": 3}}
    )
    assert result["elapsedMs"] == 3
    assert result["resolution"] == "milliseconds"


@pytest.mark.parametrize("mode,expected_calls", [("preview", 2), ("single", 1)])
def test_domain_pipeline_timing_explains_are_separate_from_result_queries(
    repo, settings, monkeypatch, mode, expected_calls
):
    calls = []
    explains = []

    async def prepare(repo, body):
        return build_plan(body, [repo.db.claims.find_one({"_id": "demo-claim-prior"})], 3021)

    def aggregate(self, pipeline, **kwargs):
        calls.append(pipeline)
        return [{"_id": "version-a", "ruleId": "rule-a", "ruleGraph": [{"_id": "version-a"}]}]

    def command(self, name, query, **kwargs):
        assert name == "explain" and kwargs["verbosity"] == "executionStats"
        assert query["maxTimeMS"] == 45000
        explains.append(query["pipeline"])
        return {
            "executionStats": {
                "executionSuccess": True,
                "executionTimeMicros": 516,
                "executionTimeMillis": 0,
            }
        }

    monkeypatch.setattr("context_knowledge_graph.explorer.prepare", prepare)
    monkeypatch.setattr(type(repo.db.rulesSets), "aggregate", aggregate)
    monkeypatch.setattr(type(repo.db), "command", command)
    with TestClient(create_app(settings, repo, OptionalMemory(settings))) as client:
        response = client.post(
            "/api/explorer/run", json={"chapter": "known", "execution_mode": mode}
        )
    events = [json.loads(line) for line in response.text.splitlines()]
    assert len(calls) == len(explains) == expected_calls
    assert calls == explains
    completed = [e for e in events if e.get("status") == "completed"]
    assert len(completed) == expected_calls
    assert all(e["serverTiming"]["elapsedMs"] == 0.516 for e in completed)
    assert all(e["serverTiming"]["measurement"] == "separate-explain-execution" for e in completed)
    assert all(e["elapsedMs"] >= 0 for e in completed)
    summary = next(e for e in events if e["kind"] == "complete")
    assert summary["aggregationCalls"] == summary["explainCalls"] == expected_calls


def test_explain_failure_keeps_domain_results_without_leaking_details(repo, settings, monkeypatch):
    async def prepare(repo, body):
        return build_plan(body, [repo.db.claims.find_one({"_id": "demo-claim-prior"})], 3021)

    monkeypatch.setattr("context_knowledge_graph.explorer.prepare", prepare)
    monkeypatch.setattr(
        type(repo.db.rulesSets),
        "aggregate",
        lambda *args, **kwargs: [{"_id": "version-a", "ruleId": "rule-a"}],
    )

    def command(*args, **kwargs):
        raise OperationFailure("SECRET_PROVIDER_DETAILS")

    monkeypatch.setattr(type(repo.db), "command", command)
    with TestClient(create_app(settings, repo, OptionalMemory(settings))) as client:
        response = client.post("/api/explorer/run", json={"chapter": "known"})
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[-1]["kind"] == "complete"
    assert all(
        e["serverTiming"] == {"status": "unavailable", "elapsedMs": None}
        for e in events
        if e.get("status") == "completed"
    )
    assert "SECRET_PROVIDER_DETAILS" not in response.text
