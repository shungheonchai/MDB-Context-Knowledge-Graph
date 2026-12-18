"""B-tree indexes the Studio relies on, and helpers that read explain output.

Search and vector indexes are managed separately (see scripts/configure_vector_index.py).
The existing rule_graph_by_id_and_dates and rule_entry_points_by_domain_and_dates
indexes were created with the fixtures and are listed so preflight can confirm them.
"""

STRATEGY = {"purpose": "traversal-strategy"}

INDEXES = [
    {
        "collection": "rulesSets",
        "name": "rule_graph_by_id_and_dates",
        "keys": [("ruleId", 1), ("effEndDate", 1), ("effStartDate", 1)],
        "options": {},
        "serves": "$graphLookup hops, rule versions, version counts",
    },
    {
        "collection": "rulesSets",
        "name": "rule_entry_points_by_domain_and_dates",
        "keys": [("ruleDomain", 1), ("entryPoint", 1), ("effEndDate", 1), ("effStartDate", 1)],
        "options": {},
        "serves": "Entry-point $match (chapter 1)",
    },
    {
        "collection": "rulesSets",
        "name": "rule_strategies_by_dates",
        "keys": [("purpose", 1), ("effEndDate", 1), ("effStartDate", 1)],
        "options": {"partialFilterExpression": STRATEGY},
        "serves": "Rule map by date, curated-rule count",
    },
    {
        "collection": "rulesSets",
        "name": "rule_entry_points_by_name",
        "keys": [("entryPoint", 1), ("ruleName", 1)],
        "options": {"partialFilterExpression": {"entryPoint": True}},
        "serves": "Rule map entry points, catalog entry list sorted by name",
    },
    {
        "collection": "rule_strategies",
        "name": "ux_claim_ref",
        "keys": [("claimRef", 1)],
        "options": {"unique": True},
        "serves": "Stored-context lookup by claim (chapter 4)",
    },
]


def plan_stages(winning):
    """Every stage of a winning plan, outermost first: [{'stage', 'index'}]."""
    found = []

    def walk(stage):
        if not stage:
            return
        found.append({"stage": stage.get("stage", "?"), "index": stage.get("indexName")})
        walk(stage.get("inputStage"))
        for child in stage.get("inputStages", []):
            walk(child)

    walk(winning.get("queryPlan", winning))
    return found


def summarize_plan(winning, stats):
    stages = plan_stages(winning)
    return {
        "plan": [s["stage"] + (f"({s['index']})" if s["index"] else "") for s in stages],
        "indexes": sorted({s["index"] for s in stages if s["index"]}),
        "collectionScan": any(s["stage"] == "COLLSCAN" for s in stages),
        "inMemorySort": any(s["stage"] == "SORT" for s in stages),
        "nReturned": stats.get("nReturned"),
        "keysExamined": stats.get("totalKeysExamined"),
        "docsExamined": stats.get("totalDocsExamined"),
        "serverMs": stats.get("executionTimeMillis"),
    }


def find_plan(report):
    """Summarize a find/count explain (executionStats verbosity)."""
    return summarize_plan(
        report.get("queryPlanner", {}).get("winningPlan", {}), report.get("executionStats", {})
    )
