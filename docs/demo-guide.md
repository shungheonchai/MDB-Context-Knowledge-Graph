# Demo guide

Follow the [setup instructions](../README.md#launch-the-studio), then open **http://localhost:8080**. Commands and source paths below are relative to the repository root unless stated otherwise.

The Studio shows how a context layer selects business context. Its output is a candidate rule and evidence bundle, not a claim-adjudication replay or a newly calculated member payment.

## The story in one sentence

An agent needs the few rules that matter for a question, with their connections and the version in force on the claim date. MongoDB does that with linked, versioned documents, one search pipeline, and key lookups, all in one database.

## Layout

- **Chapter buttons ① to ④** across the top. Each shows the pattern it demonstrates: KAG, RAG + KAG, Versions, CAG.
- **Left panel**: three sentences, one button, the result in plain words, and a closed **Under the hood** drawer.
- **Right: the rule map.** One top-down graph of the curated rules and entry points. Every chapter lights up part of the same map, so positions never move. Link colours: requires (green), supports (blue dashed), constrained by (amber dotted), overrides (red). A ring marks entry points, a ★ marks where a search started.
- **Click any rule** for its version timeline, the links in the version in force, key fields and the raw document.

## Five-minute talk track

### ① Follow the links (KAG), about 1 minute

1. Click **Run it**. Atlas finds the 5 Pricing entry points in force on 2026-10-15 (`$match`), then `$graphLookup` follows their declared links. The map lights up hop by hop: 28 rules across 4 domains.
2. Say: "No rule id was given. The rules carry their own links; the database walks them."
3. Drag the depth to 1 and run again to show a smaller neighbourhood. Depth is a distance ceiling, not a priority.
4. Open **Under the hood**: the latency waterfall shows each stage's own time, documents in and out, and the index it used. The whole walk typically takes about 2 ms in the database; `$graphLookup` makes around 10 index lookups on `rule_graph_by_id_and_dates`. The app round trip beside it is mostly network.

### ② Find a starting point (RAG + KAG), about 1.5 minutes

1. Keep the OOPM question selected and click **Run it**. Date is 2026-10-25.
2. Hybrid search (`$rankFusion` of `$search` and `$vectorSearch`) scores 20 candidates, Voyage `$rerank` reorders the top 10, and the top 3 become starting points (★ on the map).
3. Point at **Family Out-of-Pocket Accumulator Tracking**: it is not an entry point. A walk from the top only reaches it through Standard CoPay. Search dropped straight into the middle of the graph because its wording matched "OOPM", and `$graphLookup` continued from there.
4. Say: "Search finds where to start. Links find what similarity alone misses."
5. Each starting point shows how reranking moved it, for example "hybrid #1 → reranked #3".
6. Under the hood: the search controls, the expanded query, and the latency waterfall. Lexical search and vector search (which embeds the question) take roughly 100–170 ms each, `$rerank` about 80 ms, and the walk a few milliseconds. Atlas cannot yet explain `$rankFusion` in one pass, so these components are measured separately; the drawer says so.
7. Caveat: the claims record $90 on Oct 25 and $0 on Oct 30. Retrieved rules are candidates; evidence decides.

### ③ Travel in time, about 1 minute

1. The map starts at Oct 15: 31 rules, 36 links, with 18 rules marked **new** since Sep 15.
2. Drag to **Sep 15**: the map drops to 13 rules. MAC v2 had no links; MAC v3 (from Oct 1) links to the MAC version-selection and product-resolution rules, which bring 17 more dependencies.
3. Drag through **Jun 1** and **Feb 15**: the fee-cap card moves from $100 to $125 to $150, and MAC is not yet in force in February.
4. Say: "Every change is a new document with its own dates and its own links. Nothing is overwritten, so any claim can be explained with the rules of its own date. The same date filter is applied at every hop of the walk."

### ④ Reuse what is known (CAG), about 1 minute

1. Keep `gen-rule-claim-tier-3-brand` selected and click **Look it up**. One `findOne` by `claimRef` returns the stored investigation context: 12 rules and 16 links, lit on the map. Typical time is about 30 ms, compared with about 300 to 600 ms for chapter ② (run ② first to see both).
2. Pick `gen-claim-0006-oop-max-reached` and look it up: **Nothing stored**. That claim falls back to ②, and the agent stores the result for next time.
3. Say: "CAG here means context-augmented: reuse context that is already assembled. It is not a model KV cache."
4. Under the hood shows the query and its plan: `IXSCAN(ux_claim_ref)`, one key and one document examined.

## Questions you may get

- **Is the walk the rule engine?** No. `$graphLookup` returns linked candidate rules. Applicability and precedence are evaluated separately.
- **Why not a graph database?** The rules, their links, their versions and the search indexes live in the same documents. One pipeline does search, rerank and traversal, filtered by date at every hop.
- **How big can this get?** See `rule-graph-bench/` for a separate data model and latency bench (3 domains × 3,000 rules).

## Context model and limits

The **Specialty Drug Dispensing Fee Cap** (`ruleId: 467618533fe0438a98b1dde4`) is an isolated example excluded from entry points and curated hybrid strategies, shown only in chapter ③. Version 1 runs January 1 to May 1 with mock fee cap 150; version 2 runs May 1 to September 1 with cap 125; version 3 runs from September 1 onward with cap 100. End dates are exclusive. The collection has 3,021 documents, with 31 curated strategy versions.

Each rule version is a separate document. Its `ruleData`, `relationships`, `effStartDate`, and `effEndDate` belong to that version; the business `ruleId` stays stable across versions. Both the starting point and every graph hop are filtered to the chosen date. A rule that is not textually similar can still be retrieved through a declared dependency.

Discovery searches curated `purpose: traversal-strategy` documents within the larger mock collection. Other generated examples are excluded consistently, so this is not an all-corpus recall evaluation. `entryPoint` is reported rather than required during discovery, allowing Member concept rules to appear; a production procedure should apply its own execution-routing policy.

The `autoEmbed_ruleData` index includes `purpose`, `effStartDate`, and `effEndDate` as filter fields, alongside its domain/type filters. Both retrieval branches apply the same curated-purpose and effective-date scope inside Search. Vector results are capped at 50 per branch; there is no corpus-sized vector result limit or trailing applicability `$match`.

**Filtered exact** is the default vector baseline. **Filtered ANN** is an explicit comparison mode using `numCandidates: 1000` and `limit: 50`; the API also accepts `num_candidates` from 50 to 10,000. Evaluate ANN against exact results before adopting it at larger volumes. The current curated set is small, so neither an ANN speedup nor production-scale throughput is established. Cross-domain dependencies are retained during graph expansion; no Pricing-only or entry-point-only traversal filter is added.

The runtime never creates or updates Search indexes automatically. For a compatible existing vector index, run `uv run python scripts/configure_vector_index.py` from the runtime directory to inspect the proposed additions, or explicitly add `--apply` to create/update and wait for readiness. Existing embedding settings are preserved. The neutral index assets are in `demo/hybrid-search/`; the lexical index name remains configurable.

## CLI comparison and Compass export

The CLI compares the same two questions across `balanced_rrf`, `terminology_rrf`, and `context_rrf`, using equal lexical/vector RRF weights. Profiles differ in glossary expansion, lexical field boosting, and injected claim context. They do not implement Relative Score Fusion or a separate vector-result injection semantic-boosting mechanism. The CLI comparison does not include native reranking; the Studio discovery path adds it.

From `context-knowledge-graph-runtime`:

```bash
uv run python scripts/demo_hybrid_search.py
uv run python scripts/demo_hybrid_search.py --case oopm --profile terminology_rrf
uv run python scripts/demo_hybrid_search.py --case charge25 --profile context_rrf
uv run python scripts/demo_hybrid_search.py --prepare-only
uv run python scripts/demo_hybrid_search.py --vector-mode ann --num-candidates 1000
```

The default comparison issues six real Atlas queries. `--prepare-only` exports queries without issuing search/embedding queries; it still reads Atlas to resolve fixture context. Reports and Compass pipelines go to the ignored `data/hybrid-demo/` directory. Open the configured database's `rulesSets` collection in Compass Aggregations / Text mode and paste the generated `.compass.js` pipeline. Filenames use `<case>-<profile>.compass.js`, for example `oopm-terminology_rrf.compass.js`.

Compare all three profiles on both questions. Inspect `scoreDetails`, expansions, injected claim facts, and connected versions; fusion scores are relevance signals, not probabilities of applicability. Do not promise a particular ranking: results can vary with data, indexes, and retrieval behavior. A rank change on two questions is a demonstration, not an accuracy evaluation.

Both comparison branches restrict candidates to curated traversal-strategy documents and the effective date. Discovery reports entry-point flags rather than requiring them, allowing concept candidates. The comparison script reads business collections and writes reports locally; it does not create Search indexes.

## Reproduce the retrieval comparison

From the runtime directory, run `uv run python scripts/benchmark_hybrid_search.py`. This executes both questions across three profiles with exact and ANN retrieval: twelve real hybrid queries, with no reranking or graph stages. It records top-20 result overlap/order, eligible-version counts, and observed elapsed times in ignored `data/hybrid-performance-comparison.json`.

An optional `--baseline <path>` compares exact results against a prior JSON report containing `comparisons` with `case`, `profile`, `ids`, and `elapsedMs`. The prefilter migration baseline is a local artifact, not distributed fixture data. Measurements include query embedding, network, and cache effects. Hybrid top-20 overlap is not a vector-only recall score or a production load benchmark.
