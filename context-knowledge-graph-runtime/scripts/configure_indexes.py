"""Check, create, and verify the B-tree indexes behind every Studio query.

Preflight (default) lists existing vs. missing indexes and explains each Studio query.
--apply creates only the missing indexes, then explains the queries again.
Indexes are metadata only; no document is changed.
"""

import argparse
import json
from datetime import UTC, datetime

from bson import ObjectId

from context_knowledge_graph.config import Settings
from context_knowledge_graph.explorer import (
    MAC_RULE,
    STRATEGY_SCOPE,
    entry_filter,
    interval,
    map_filter,
)
from context_knowledge_graph.indexes import INDEXES, find_plan
from context_knowledge_graph.repository import Repository

DATE = datetime(2026, 10, 15, tzinfo=UTC)


def studio_queries():
    rule = ObjectId(MAC_RULE)
    return [
        ("map by date (chapter 3)", "rulesSets", {"filter": map_filter(DATE)}),
        ("entry points (chapter 1 $match)", "rulesSets", {"filter": entry_filter("Pricing", DATE)}),
        (
            "$graphLookup hop",
            "rulesSets",
            {"filter": {"ruleId": {"$in": [rule]}, **interval(DATE)}},
        ),
        (
            "catalog entry list",
            "rulesSets",
            {"filter": {"entryPoint": True}, "sort": {"ruleName": 1}},
        ),
        ("curated count", "rulesSets", {"filter": STRATEGY_SCOPE}),
        ("rule versions", "rulesSets", {"filter": {"ruleId": rule}, "sort": {"effEndDate": 1}}),
        (
            "stored context (chapter 4)",
            "rule_strategies",
            {"filter": {"claimRef": "gen-rule-claim-tier-3-brand"}},
        ),
    ]


def existing(db):
    return {
        (spec["collection"], spec["name"]): {
            i["name"]: i for i in db[spec["collection"]].list_indexes()
        }.get(spec["name"])
        for spec in INDEXES
    }


def same_keys(index, spec):
    return list(index["key"].items()) == spec["keys"]


def verify(db):
    results = []
    for label, collection, command in studio_queries():
        report = db.command("explain", {"find": collection, **command}, verbosity="executionStats")
        summary = find_plan(report)
        results.append({"query": label, **summary})
        flag = (
            "SCAN" if summary["collectionScan"] else ("SORT" if summary["inMemorySort"] else "ok")
        )
        print(
            f"  {flag:4} {label:34} {' > '.join(summary['plan'])}  "
            f"keys={summary['keysExamined']} docs={summary['docsExamined']} "
            f"returned={summary['nReturned']}"
        )
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Create missing indexes")
    args = parser.parse_args()
    repo = Repository(Settings())
    try:
        db = repo.db
        current = existing(db)
        missing = []
        print(f"Database {db.name}")
        for spec in INDEXES:
            index = current[(spec["collection"], spec["name"])]
            if index is None:
                state = "missing"
                missing.append(spec)
            elif not same_keys(index, spec):
                raise SystemExit(
                    f"{spec['collection']}.{spec['name']} exists with different keys; "
                    "resolve manually"
                )
            else:
                state = "present"
            print(f"  {state:8} {spec['collection']}.{spec['name']}  ({spec['serves']})")
        if args.apply:
            for spec in missing:
                db[spec["collection"]].create_index(
                    spec["keys"], name=spec["name"], **spec["options"]
                )
                print(f"  created  {spec['collection']}.{spec['name']}")
        elif missing:
            print("Preflight only. Re-run with --apply to create the missing indexes.")
        print("Studio query plans:")
        results = verify(db)
        print(json.dumps({"collectionScans": sum(r["collectionScan"] for r in results)}))
    finally:
        repo.close()


if __name__ == "__main__":
    main()
