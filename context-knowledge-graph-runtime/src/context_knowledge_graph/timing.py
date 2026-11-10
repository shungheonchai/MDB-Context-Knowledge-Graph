"""Server-reported operation timing for the verified unsharded explain shapes."""

import math
from numbers import Real


def explain_timing(report):
    """Use operation counters, never summed/cumulative per-stage estimates.

    MongoDB's unsharded cursor executionStats uses the operation-wide elapsed
    timer when explain serializes the completed pipeline. Its scope differs
    from the cursor stage's executionTimeMillisEstimate. This was verified on
    the demo deployment with downstream work and MongoDB's explain source.
    """
    missing = {"status": "unavailable", "elapsedMs": None}
    if report.get("shards") or report.get("splitPipeline"):
        return missing
    stats = report.get("executionStats")
    source = "executionStats"
    if not stats:
        stages = report.get("stages", [])
        if not stages or "$cursor" not in stages[0]:
            return missing
        stats = stages[0]["$cursor"].get("executionStats")
        source = "stages[0].$cursor.executionStats"
    if not stats or stats.get("executionSuccess") is not True:
        return missing
    for field, divisor, resolution in [
        ("executionTimeMicros", 1000, "microseconds"),
        ("executionTimeMillis", 1, "milliseconds"),
    ]:
        value = stats.get(field)
        if (
            isinstance(value, Real)
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value >= 0
        ):
            return {
                "status": "available",
                "elapsedMs": value / divisor,
                "source": source + "." + field,
                "resolution": resolution,
                "measurement": "separate-explain-execution",
                "scope": "server-operation",
            }
    return missing


def measure_server_timing(database, pipeline):
    report = database.command(
        "explain",
        {"aggregate": "rulesSets", "pipeline": pipeline, "cursor": {}, "maxTimeMS": 45000},
        verbosity="executionStats",
    )
    return explain_timing(report)
