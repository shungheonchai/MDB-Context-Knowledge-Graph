# Context Engineering Studio on Kanopy

Use [the deployment guide](../kanopy.md) for company access and operational details.
This file records this app's configuration and launch progress.

## Deployment configuration

| Setting | Value |
|---|---|
| Cluster | `api.staging.corp.mongodb.com` |
| Namespace | `sa-demo` |
| Helm release | `context-knowledge-graph` |
| Deployment | `context-knowledge-graph-web-app` (confirmed by Helm rendering) |
| Intended URL | `https://context-knowledge-graph.sa-demo.staging.corp.mongodb.com` |
| Deployment branch | `main` |
| Helm chart | `mongodb/web-app`, pinned to `4.24.3` |
| Container port | `8000` |
| Health route | `/api/health` |
| Atlas database | `aira_context_demo` |
| Lexical index | `aira_rules_lexical` |
| Runtime Secret | `context-knowledge-graph-secret` |

[The Drone pipeline](../.drone.yml) builds from `context-knowledge-graph-runtime`,
publishes a commit-specific image to ECR, and deploys [the staging values](../kanopy/staging.yaml).
The app is read-only and needs only the Atlas connection string, which is held in the
runtime Secret.

The ingress is internal and has no additional MANA authorization-group restriction.
The application uses its existing synthetic-demo identity; it has no per-user login.

## Verified on November 10, 2026

- Refreshed the existing Kanopy OIDC login and confirmed permission to read pods in `sa-demo`.
- Confirmed no existing deployment, service, or ingress used this release name.
- Downloaded chart `4.24.3`, rendered it, and validated all three generated resources
  with Kubernetes server-side dry run. Service and probes target port `8000`.
- Built the production image for `linux/amd64`.
- Started that image as UID `10001` using only the necessary Atlas configuration.
  `/`, `/api/health`, `/api/config`, `/api/claims`, and `/api/explorer/catalog` returned
  HTTP 200. The Atlas-backed claims route returned 73 synthetic claims.
- Stopped the validation container cleanly.
- Ran the Python suite from the runtime directory: 54 passed.
- Created `context-knowledge-graph-secret` in staging `sa-demo` containing only
  `CONTEXT_KNOWLEDGE_GRAPH_MONGODB_URI`, read directly from the existing local `.env`.
  No credential was printed or written into deployment files.
- Confirmed the namespace contains the expected Drone credential keys:
  `tiller-token/token`, `ecr/ecr_access_key`, and `ecr/ecr_secret_key`.
- Reviewed both existing Git revisions for common secret patterns and the local Atlas
  URI. The only pattern match was the test placeholder `mongodb://unused`.
  This is a limited automated check, not a complete audit of repository contents.

## Company repository

The approved company repository is
[`10gen/SA-Context-Knowledge-Graph`](https://github.com/10gen/SA-Context-Knowledge-Graph).
It was created empty, the authenticated user has admin access, and the `everyone`
team already has access. A separate `kanopy` Git remote preserves the personal `origin`.

## Deployment result — November 10, 2026

- [Drone build #1](https://drone.corp.mongodb.com/10gen/SA-Context-Knowledge-Graph/1)
  passed for commit `af5f5294184bae184b24b73c62a8c853ce6f1036`.
- Deployment `context-knowledge-graph-web-app` rolled out successfully with one
  available replica, zero restarts at verification, and image
  `795250896452.dkr.ecr.us-east-1.amazonaws.com/sa-demo/context-knowledge-graph:git-af5f529`.
- Drone activation and all three repository secrets are confirmed. Pull-request
  exposure is disabled for every secret. The helper's initial metadata check was
  too strict: Drone omits false boolean fields. That verifier is corrected; the
  credential writes had succeeded and do not need to be repeated.
- Direct pod requests to `/api/health` and `/api/config` return HTTP 200.
- The ingress redirects unauthenticated requests to company Okta sign-in. Do not
  count that login page's HTTP 200 as an application check.
- Atlas connectivity succeeded after the user added the documented staging NAT
  addresses to the Atlas project's IP Access List.
- Deployed-pod verification returned HTTP 200 for `/`, `/api/health`, `/api/config`,
  `/api/claims`, and `/api/explorer/catalog`. Claims returned 73 synthetic records;
  database is `aira_context_demo`, LLM is disabled, and context writes are disabled.
- The known-rule full pipeline completed with 5 seed documents and 10 connected
  rule versions (one aggregation and one separate timing explain).
- The discover full pipeline, including hybrid retrieval and native reranking,
  completed with 3 seed documents and 8 connected rule versions (one aggregation).
- These functional checks ran inside the deployed pod against its HTTP server,
  exercising Kanopy-to-Atlas connectivity. The unauthenticated external ingress
  was separately confirmed to redirect to company sign-in; an authenticated
  browser interaction was not part of these automated checks.

**Demo URL:** https://context-knowledge-graph.sa-demo.staging.corp.mongodb.com

## Release 2 — December 17, 2026

Four-chapter Studio (KAG, RAG + KAG, versions, CAG), per-stage latency under
"Under the hood", indexed Studio queries, and removal of the legacy agent explorer.

- Commit `f4e16061a677dd0603e808b9110e3e74c0c9fd3c`, signed, pushed to `main` on the
  company repository. Drone built and deployed it; no pipeline or Helm values changes
  were needed beyond removing the unused LLM, context-write and timeout variables from
  `kanopy/staging.yaml`.
- Before pushing: `uv lock --check`, a clean `npm ci` + build, an import of the runtime
  without dev dependencies, 39 backend tests, 5 browser tests against Atlas, and a
  secret-pattern scan of the staged diff (no matches). A local `linux/amd64` image build
  was skipped because Docker Desktop required an organization sign-in; Drone built the
  image instead.
- Atlas indexes were created beforehand with
  `uv run python scripts/configure_indexes.py --apply` (metadata only):
  `rulesSets.rule_strategies_by_dates`, `rulesSets.rule_entry_points_by_name`, and
  `rule_strategies.ux_claim_ref`. Re-running the script reports zero collection scans.
- Rollout: `deployment "context-knowledge-graph-web-app" successfully rolled out`,
  image `795250896452.dkr.ecr.us-east-1.amazonaws.com/sa-demo/context-knowledge-graph:git-f4e1606`,
  one pod Running with zero restarts.
- In-pod checks against `http://127.0.0.1:8000` (exercising Kanopy-to-Atlas):

  | Check | Result |
  |---|---|
  | `/`, `/api/health`, `/api/explorer/catalog` | 200; `aira_context_demo`, 3,021 rule versions, 31 curated |
  | `/api/explorer/map` on Sep 15 / Oct 15 | 13 rules, 16 links / 31 rules, 36 links |
  | `/api/explorer/map/plan` | `OR` of `rule_strategies_by_dates` and `rule_entry_points_by_name`, no collection scan |
  | Rule versions (fee cap) | v1 150, v2 125, v3 100 |
  | Stored context | hit: 12 rules via `IXSCAN(ux_claim_ref)`; OOPM claim: miss |
  | ① run + profile | 5 entry points, 28 rules, 8 ms app time; 2.0 ms in the database |
  | ② run + profile | 3 seeds (hybrid #8, #2, #1), 19 rules, 347 ms; `$search` 66 ms, `$vectorSearch` 128 ms, `$rerank` 81 ms, `$graphLookup` 5 ms |

- The profile endpoint's `$indexStats` read works with the deployed Atlas user.
- The external URL still returns 302 to company sign-in for unauthenticated requests.

The [authoritative Kanopy staging NAT list](https://github.com/10gen/kanopy-docs/blob/master/docs/production/cluster_whitelists.md)
contains `35.174.21.138/32`, `35.174.112.8/32`, and `35.170.235.251/32`.
All three are needed because outbound connections can use the staging cluster's
NAT gateways. Each `/32` allows just one address. These entries permit network
reachability; Atlas database authentication and TLS remain required.

## Release 3 — December 17, 2026

Dependency security patch; no application changes.

- Commit `9bbeade`, pushed to `main`. Drone built and deployed it, and the image is
  `795250896452.dkr.ecr.us-east-1.amazonaws.com/sa-demo/context-knowledge-graph:git-9bbeade`.
- Closed all four open Dependabot alerts: `vite` 7.3.7 to 7.3.8 (critical, dev server),
  `semver` 6.3.1 to 6.3.2 (medium, build time), `dnspython` 2.9.0 to 2.9.2 (high, runtime)
  and `opentelemetry-api` 1.45.1 to 1.46.2 (medium, runtime; installed through FastAPI).
  `npm audit` reports 0 vulnerabilities and GitHub reports 0 open alerts.
- Before pushing: 39 backend tests, lint, lockfile check, frontend build, and 5 browser tests
  against Atlas. The newer OpenTelemetry release adds a deprecation warning raised inside
  FastAPI's own telemetry module; it does not affect behavior.
- Rollout succeeded with one pod Running and zero restarts. In-pod checks returned the same
  results as Release 2 (catalog 3,021 / 31, map 31 rules, stored-context hit, chapter ① and
  ② runs and profiles), and the pod reports `dnspython 2.9.2` and `opentelemetry-api 1.46.2`.

## Release procedure

1. Add the approved company URL as a separate remote named `kanopy`, preserving
   the current personal `origin`. Inspect the company remote before pushing, so
   any existing history is preserved.
2. Review and commit the intended app source and deployment files. Stage the paths
   explicitly (`README.md`, `docs/`, `kanopy/`, `context-knowledge-graph-runtime/`).
   Exclude `.env`, local `data/`, `output/`, `tmp/`, `rule-graph-bench/`, customer
   reference files, generated assets, and caches. Avoid an unreviewed `git add .`.
   Commits are signed through 1Password; unlock it before committing.
3. Push `main` to the approved company repository. Activate it in
   [Drone](https://drone.corp.mongodb.com), syncing repositories if necessary.
4. Configure Drone repository secrets `staging_kubernetes_token`, `ecr_access_key`,
   and `ecr_secret_key` from the existing namespace secrets. Transfer values
   directly into Drone without printing them into command output or chat.
   Keep pull-request secret exposure disabled.
5. Trigger the push pipeline after activation and secret setup, then inspect the
   build and deploy steps. Confirm the deployed tag matches the source commit.
6. Verify the rollout and hosted behavior using the commands below. Exercise all four
   chapters in the hosted Studio, including "Under the hood" for ① and ②.

For later releases, steps 1, 3 and 4 are already done: push signed commits on `main`
to the `kanopy` remote and Drone builds and deploys them. If `kubectl` reports
"Refresh token expired", run `kanopy-oidc kube login` first. If Studio queries change,
run `scripts/configure_indexes.py` (preflight, then `--apply`) before deploying.

```bash
export KUBECONFIG="$HOME/.kube/config.staging"
kubectl --context api.staging.corp.mongodb.com --namespace sa-demo \
  rollout status deployment/context-knowledge-graph-web-app --timeout=120s
kubectl --context api.staging.corp.mongodb.com --namespace sa-demo \
  get deployment context-knowledge-graph-web-app \
  -o jsonpath='{.spec.template.spec.containers[0].image}'
curl --fail --show-error \
  https://context-knowledge-graph.sa-demo.staging.corp.mongodb.com/api/health
kubectl --context api.staging.corp.mongodb.com --namespace sa-demo \
  exec deploy/context-knowledge-graph-web-app -- /app/.venv/bin/python -c \
  "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/api/explorer/catalog').status)"
```

The external URL redirects unauthenticated requests to company sign-in, so check
Atlas-backed routes from inside the pod as above.

The health route confirms the HTTP process is running; it does not test Atlas.
The local container checks do not establish connectivity from Kanopy. Verify
Atlas-backed hosted routes and full retrieval after rollout. If those fail,
inspect pod events and Atlas network access before changing credentials or
allowlists. Never add `0.0.0.0/0` as a deployment shortcut.
