from datetime import UTC, datetime

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from context_knowledge_graph.api import create_app

ROOT = ObjectId("467618533fe0438a98b1dde9")
CHILD = ObjectId("467618533fe0438a98b1dde7")
NEW = ObjectId("467618533fe0438a98b1dd01")
OPEN = datetime(9999, 12, 31, tzinfo=UTC)


def day(text):
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def rule(rule_id, name, version, start, end, links=(), entry=False, purpose="traversal-strategy"):
    return {
        "ruleId": rule_id,
        "ruleName": name,
        "ruleDomain": "Pricing",
        "ruleType": "Calculation",
        "version": version,
        "entryPoint": entry,
        "purpose": purpose,
        "effStartDate": day(start),
        "effEndDate": end if isinstance(end, datetime) else day(end),
        "ruleData": {"cap": version * 10},
        "relationships": [{"relationship": t, "targetRuleId": r} for t, r in links],
    }


@pytest.fixture
def client(repo, settings):
    repo.db.rulesSets.insert_many(
        [
            rule(ROOT, "Root copay", 1, "2026-01-01", "2026-10-01", [("requires", CHILD)], True),
            rule(
                ROOT,
                "Root copay",
                2,
                "2026-10-01",
                OPEN,
                [("requires", CHILD), ("supports", NEW)],
                True,
            ),
            rule(CHILD, "Family accumulator", 1, "2026-01-01", OPEN),
            rule(NEW, "New dependency", 1, "2026-10-01", OPEN),
            rule(ObjectId(), "Unrelated library rule", 1, "2026-01-01", OPEN, purpose=None),
        ]
    )
    repo.db.rule_strategies.insert_one(
        {
            "_id": "strategy-1",
            "claimRef": "demo-claim-current",
            "status": "ready-for-evaluation",
            "entryRuleIds": [str(ROOT)],
            "nodes": [{"ruleId": str(ROOT), "ruleName": "Root copay", "version": 2}],
            "edges": [],
        }
    )
    with TestClient(create_app(settings, repo)) as test_client:
        yield test_client


def test_map_shows_only_rules_and_links_in_force_on_the_date(client):
    before = client.get("/api/explorer/map", params={"as_of": "2026-09-15"}).json()
    after = client.get("/api/explorer/map", params={"as_of": "2026-10-15"}).json()
    assert {n["name"] for n in before["nodes"]} == {"Root copay", "Family accumulator"}
    assert {n["name"] for n in after["nodes"]} == {
        "Root copay",
        "Family accumulator",
        "New dependency",
    }
    assert [link["type"] for link in before["links"]] == ["requires"]
    assert sorted(link["type"] for link in after["links"]) == ["requires", "supports"]
    root = next(n for n in after["nodes"] if n["name"] == "Root copay")
    assert root["version"] == 2 and root["versions"] == 2 and root["entryPoint"] is True
    assert client.get("/api/explorer/map", params={"as_of": "soon"}).status_code == 400


def test_rule_versions_are_ordered_and_name_their_links(client):
    body = client.get(f"/api/explorer/rules/{ROOT}/versions").json()
    assert [v["version"] for v in body["versions"]] == [1, 2]
    assert [link["targetName"] for link in body["versions"][1]["relationships"]] == [
        "Family accumulator",
        "New dependency",
    ]
    assert client.get("/api/explorer/rules/not-an-id/versions").status_code == 404
    assert client.get(f"/api/explorer/rules/{ObjectId()}/versions").status_code == 404


def test_stored_context_is_an_exact_key_lookup_with_hit_and_miss(client):
    hit = client.get("/api/explorer/context/demo-claim-current").json()
    assert hit["hit"] is True and hit["claimFound"] is True
    assert hit["context"]["entryRuleIds"] == [str(ROOT)]
    assert hit["query"] == 'db.rule_strategies.findOne({ claimRef: "demo-claim-current" })'
    miss = client.get("/api/explorer/context/demo-claim-prior").json()
    assert miss["hit"] is False and miss["context"] is None and miss["claimFound"] is True
