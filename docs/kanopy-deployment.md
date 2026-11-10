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
The app runs with LLM and context writes disabled. Optional LLM and memory credentials
are neither included in the image nor copied into the runtime Secret.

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

The runtime Secret is created. The intended URL still requires a successful Drone
build, rollout, and hosted functional verification.

Source commit `1c4539d` was pushed successfully to company `main`. Drone activation
is confirmed. All three repository secrets are visible in Drone with pull-request
exposure disabled. The setup helper initially reported a false verification failure
because Drone omits false boolean fields; `scripts/configure_kanopy_drone.py` now
accepts that documented response shape. No secret reconfiguration is required.

## Continue after the repository is available

1. Add the approved company URL as a separate remote named `kanopy`, preserving
   the current personal `origin`. Inspect the company remote before pushing, so
   any existing history is preserved.
2. Review and commit the intended app source and deployment files. Existing local
   app changes include the imported `timing.py`; it must accompany `explorer.py`.
   Exclude `.env`, local `data/`, `output/`, `tmp/`, customer reference files,
   generated assets, and caches. Avoid an unreviewed `git add .`.
3. Push `main` to the approved company repository. Activate it in
   [Drone](https://drone.corp.mongodb.com), syncing repositories if necessary.
4. Configure Drone repository secrets `staging_kubernetes_token`, `ecr_access_key`,
   and `ecr_secret_key` from the existing namespace secrets. Transfer values
   directly into Drone without printing them into command output or chat.
   Keep pull-request secret exposure disabled.
5. Trigger the push pipeline after activation and secret setup, then inspect the
   build and deploy steps. Confirm the deployed tag matches the source commit.
6. Verify the rollout and hosted behavior using the commands below. Exercise both
   known-rule traversal and discover/hybrid search in the hosted Studio.

```bash
export KUBECONFIG="$HOME/.kube/config.staging"
kubectl --context api.staging.corp.mongodb.com --namespace sa-demo \
  rollout status deployment/context-knowledge-graph-web-app --timeout=120s
kubectl --context api.staging.corp.mongodb.com --namespace sa-demo \
  get deployment context-knowledge-graph-web-app \
  -o jsonpath='{.spec.template.spec.containers[0].image}'
curl --fail --show-error \
  https://context-knowledge-graph.sa-demo.staging.corp.mongodb.com/api/health
curl --fail --show-error \
  https://context-knowledge-graph.sa-demo.staging.corp.mongodb.com/api/claims
```

The health route confirms the HTTP process is running; it does not test Atlas.
The local container checks do not establish connectivity from Kanopy. Verify
Atlas-backed hosted routes and full retrieval after rollout. If those fail,
inspect pod events and Atlas network access before changing credentials or
allowlists. Never add `0.0.0.0/0` as a deployment shortcut.
