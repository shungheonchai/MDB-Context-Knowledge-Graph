# Development guide

Use the [root README](../README.md) for Docker setup and environment configuration. The only local configuration file is `context-knowledge-graph-runtime/.env`; there is no root environment file. Commands below run from `context-knowledge-graph-runtime` unless specified otherwise.

## Code map

| Path within the runtime | Responsibility |
|---|---|
| `src/context_knowledge_graph/api.py` | FastAPI lifecycle, health check, and static UI serving. |
| `src/context_knowledge_graph/explorer.py` | Studio endpoints: catalog, rule map by date, rule versions, stored-context lookup, and streamed retrieval runs. |
| `src/context_knowledge_graph/retrieval.py` | Shared hybrid profiles, glossary/context steering, and Compass serialization. |
| `src/context_knowledge_graph/repository.py` | Atlas client and JSON/digest helpers. |
| `src/context_knowledge_graph/profiling.py` | Per-stage latency from explain `executionStats` (same-pipeline for ①, component explains for ②). |
| `src/context_knowledge_graph/indexes.py` | B-tree index specs the Studio relies on, and explain-plan summaries. |
| `src/context_knowledge_graph/timing.py` | Extract operation-wide server timing from supported execution-stat explains; reject stage estimates and unknown scopes. |
| `src/context_knowledge_graph/context_schema.py` | Context-mirror document shape used by the migration script. |
| `src/context_knowledge_graph/config.py` | Configuration and local environment loading. |
| `web/src/App.jsx` | Page shell, chapter navigation, map loading and layout. |
| `web/src/chapters.jsx` | The four chapters and their "Under the hood" drawers. |
| `web/src/RuleMap.jsx`, `web/src/graph.js` | Shared rule map (`@xyflow/react`), top-down DAG layout, highlight logic. |
| `web/src/RuleCard.jsx` | Rule side card: version timeline, links, raw document. |
| `scripts/` | Query comparison, index setup, and fixture maintenance. |

Studio endpoints, all read-only:

| Endpoint | Purpose |
|---|---|
| `GET /api/explorer/catalog` | Counts, entry points, search indexes, cases, profiles, featured rules, and claims for the context lookup. |
| `GET /api/explorer/map?as_of=YYYY-MM-DD` | Curated rules and entry points in force on the date, with their declared links. |
| `GET /api/explorer/rules/{ruleId}/versions` | Every effective-dated version of one rule, with link target names. |
| `GET /api/explorer/context/{claimId}` | Exact-key `rule_strategies` lookup by `claimRef` (hit or miss), with timing and query plan. |
| `POST /api/explorer/prepare`, `POST /api/explorer/run` | Build and stream the entry-point (①) or hybrid (②) retrieval pipelines. The UI sends `execution_mode: "single"` and `server_timing: false`, so each run is one aggregation. |
| `POST /api/explorer/profile` | Per-stage latency, documents in/out and index use for the pipeline a run executed. |
| `GET /api/explorer/map/plan?as_of=` | Query plan for the rule-map query (③). |

## Indexes

Every Studio query is served by an index. `scripts/configure_indexes.py` lists the expected B-tree indexes, creates missing ones with `--apply` (metadata only), and re-explains each Studio query to show its plan:

```bash
uv run python scripts/configure_indexes.py          # preflight
uv run python scripts/configure_indexes.py --apply  # create missing indexes
```

| Index | Serves |
|---|---|
| `rulesSets.rule_graph_by_id_and_dates` `{ruleId, effEndDate, effStartDate}` | Every `$graphLookup` hop, rule versions (sorted by `effEndDate` to follow the index), version counts |
| `rulesSets.rule_entry_points_by_domain_and_dates` | Entry-point `$match` (①) |
| `rulesSets.rule_strategies_by_dates` `{purpose, effEndDate, effStartDate}`, partial on curated rules | Rule map, curated count |
| `rulesSets.rule_entry_points_by_name` `{entryPoint, ruleName}`, partial on entry points | Rule map entry branch, catalog entry list without an in-memory sort |
| `rule_strategies.ux_claim_ref` `{claimRef}`, unique | Stored-context lookup (④) |

Hybrid search uses the `aira_rules_lexical` Search index and the `autoEmbed_ruleData` vector index; each branch then fetches its hits by `_id`. Exact vector search over the ~31 filtered curated rules is the right choice at this size; ANN remains the at-scale option.

## How stage latency is measured

Each run executes the pipeline once. The UI then calls `/profile`:

- **① Follow:** one `explain` with `executionStats` of the exact pipeline. Each stage reports a cumulative `executionTimeMillisEstimate`; a stage's own time is the difference from the previous stage. The `$match` row shows its index and keys/docs examined. `$graphLookup` does not report its inner index use in explain, so an `$indexStats` delta taken around the explain shows the lookups on `rule_graph_by_id_and_dates`.
- **② Find:** Atlas 9.0.9 fails an `executionStats` explain of any two-input `$rankFusion` (`"index" is required`). The profile explains the lexical branch, the vector branch (including query embedding) and the post-fusion stages separately. The post-fusion explain is fed the same 20 fused candidates in fused order; the optimizer folds the first `$limit` into that feed's top-k `$sort`, shown as the `$limit` row. The fusion merge itself is not reported.

Estimates have millisecond resolution, so fast stages show "<1 ms". The app round trip shown beside them adds network and driver time.

## Local development

Prerequisites: Python 3.11+, uv, Node compatible with the Vite toolchain, and configured Atlas fixtures. The Docker build uses Python 3.12 and Node 22.

```bash
uv sync
npm ci --prefix web
npm run build --prefix web
uv run uvicorn context_knowledge_graph.api:app --host 127.0.0.1 --port 8000
```

For frontend hot reload, run `npm run dev --prefix web` in another terminal. Vite proxies API requests to port 8000.

## Validation

```bash
uv run pytest -q
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
npm run build --prefix web
```

Backend tests use in-memory synthetic fixtures and do not modify Atlas. With Docker serving port 8080, run Studio browser checks from the `web` directory:

```bash
npx playwright test
```

Set `STUDIO_URL=http://127.0.0.1:8000` to test a local uvicorn server instead. Playwright is configured to use installed Google Chrome. Browser checks use real Atlas retrieval, including embeddings and reranking, and only read data.

The current baseline was checked on December 17, 2026: **39 backend tests and 5 Studio browser tests passed** against the `aira_context_demo` fixtures, alongside lint and the frontend build.

## Persistence and extension points


The application keeps no local state and never writes to Atlas. This is a **single-process, single-replica synthetic demo**; authenticated end-user identity and per-client authorization remain extension points. The Compose port is bound only to your computer.

The earlier LangGraph agent explorer (`/legacy`), its LLM and memory adapters, and the pricing smoke script were removed in December 2026. Use git history if you need them.


## Search performance controls

Shared retrieval uses purpose/date prefilters inside Vector Search with a fixed 50-result branch budget. `vector_mode` selects `exact` (default) or `ann`; `num_candidates` defaults to 1,000 for ANN. The UI sends `execution_mode: "single"`; the API still accepts `"preview"` for cumulative stage previews. Single-pass API streams mark intermediate stages as included without supplying rows or stage timings; the final event reports one aggregation and total pipeline elapsed time. Existing rerank limits remain 20 hybrid candidates → first 10 reranked → top 3 graph seeds.

Search-index migration and result comparison are explicit CLI operations documented in the [demo guide](demo-guide.md#reproduce-the-retrieval-comparison). They are never triggered by opening the UI. Ordinary rule traversal and entry-point indexes are separate from the Search indexes.


## Database timing for entry-point runs (①)

Known-entry-point runs retain `elapsedMs` for the normal result-query app timing, measured before any explain. A separate bounded execution-stat explain supplies `serverTiming` (`elapsedMs`, `source`, `resolution`, `measurement`, and `scope`) for each completed stage. Completion events report `explainCalls` separately from result `aggregationCalls`. Only entry-point runs request these diagnostics; hybrid behavior is unchanged.

Operation counters prefer microsecond precision, support millisecond counters with their stated resolution, and reject unsupported sharded layouts, failed stats, invalid numeric values, or estimate-only output. Explain failure does not discard result rows or leak server exception details. The UI's primary domain comparison never falls back to app timing. This is an additional explain execution, not same-run profiling; no database profiling setting is changed.
