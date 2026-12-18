# Context Knowledge Graph

A local Context Engineering Studio that shows how an AI agent finds the right rules in MongoDB: graph traversal (KAG), hybrid search with reranking (RAG), effective-dated rule versions, and stored-context lookup (CAG), using synthetic pharmacy-pricing data.

## Before you start

You need:

- Docker running with Docker Compose available—for example, through Docker Desktop.
- Access to an Atlas database containing the compatible demo data and ready Search indexes.
- A MongoDB connection string with permission to read that data, and network access to the Atlas deployment.

The app does not load the complete dataset or provision Atlas automatically. For the quickest setup, connect to an existing demo deployment. An empty database will not run the demonstration; index definitions alone do not supply the sample data.

You do not need a separate Python or Node installation, an LLM API key, or a memory service to launch the Studio with Docker.

## Launch the Studio

### 1. Create the configuration file

From the repository root:

```bash
cd context-knowledge-graph-runtime
cp .env.example .env
```

### 2. Fill in your Atlas settings

Open `.env` and set these three values:

```dotenv
CONTEXT_KNOWLEDGE_GRAPH_MONGODB_URI=<your connection string>
CONTEXT_KNOWLEDGE_GRAPH_DATABASE=<existing database name>
CONTEXT_KNOWLEDGE_GRAPH_LEXICAL_INDEX=<existing lexical search index name>
```

Use the actual names supplied with your demo database access. The database and lexical-index names in `.env.example` are examples; they do not create or rename anything in Atlas.

Leave the other template defaults unchanged.

The demo also expects a Vector Search index named `autoEmbed_ruleData`, including purpose and effective-date filters, and support for native hybrid search, automated embeddings, and `$rerank`. If you need to configure the indexes, use the [index setup notes](docs/demo-guide.md#context-model-and-limits), [lexical definition](context-knowledge-graph-runtime/demo/hybrid-search/lexical-index.json), and [vector definition](context-knowledge-graph-runtime/demo/hybrid-search/vector-index.json).

The Studio also needs five ordinary indexes so that no query reads a whole collection. Three were added in December 2026 to replace collection scans. From `context-knowledge-graph-runtime`, check them and create any that are missing:

```bash
uv run python scripts/configure_indexes.py          # preflight: lists indexes and query plans
uv run python scripts/configure_indexes.py --apply  # create missing indexes (metadata only)
```

See [the data guide](docs/data-guide.md#indexes-added-to-avoid-collection-scans-december-17-2026) for what each index replaced.

### 3. Start the app

```bash
docker compose up --build -d
```

The first build downloads dependencies and can take a few minutes. Once the app has started, open **http://localhost:8080**.

## Stop the app

From `context-knowledge-graph-runtime`:

```bash
docker compose down
```

## Explore the demo

The page tells one story in four chapters. Every chapter draws on the same rule map, so a newcomer sees where each retrieval starts and what it reaches.

- **① Follow the links (KAG):** start at the Pricing entry points and follow declared rule relationships with `$graphLookup`, hop by hop.
- **② Find a starting point (RAG + KAG):** hybrid search (`$rankFusion` of lexical and vector search) plus `$rerank` picks three starting rules. For the OOPM question, one lands mid-graph rather than at an entry point. `$graphLookup` then follows their links.
- **③ Travel in time:** move the claim date and the map shows only the rule versions and links in force that day. The fee-cap and MAC cards show the same rule changing across versions.
- **④ Reuse what is known (CAG):** fetch a claim's stored context by key, with no search and no walk. A claim with nothing stored shows the fall-back to ②.

Click any rule to see its versions, links and raw document. **Under the hood** in each chapter holds the Compass pipeline, stage timings and the search controls.

The Studio reads business data without modifying it. Retrieved rules are candidate evidence, not proof that they determined a recorded claim payment.

## Documentation

| Guide | Purpose |
|---|---|
| [Demo guide](docs/demo-guide.md) | Five-minute talk track, index setup, and Compass pipelines. |
| [Data guide](docs/data-guide.md) | Document models, fixture inventory, and maintenance scripts. |
| [Development guide](docs/development.md) | Code structure, local development, and testing. |
| [Kanopy deployment](docs/kanopy-deployment.md) | Company demo configuration, verified launch progress, and remaining deployment steps. |
