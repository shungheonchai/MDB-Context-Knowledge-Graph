# Kanopy Deployment Guide

> **Last validated:** September 2026
> A practical, repeatable path for deploying a containerized application to
> MongoDB's internal Kanopy staging environment.

This guide separates one-time access setup from per-application deployment.
Follow the sections in order on your first deployment. For later releases, use
the [Routine deployment checklist](#routine-deployment-checklist).

It is written for MongoDB employees deploying an HTTP application to the `sa-demo`
namespace in Kanopy staging. It covers the complete technical path, but it
cannot grant organizational approvals or create credentials on your behalf.
Where approval is required, the guide names the system and the evidence needed
to confirm access.

## Contents

1. [Deployment flow](#deployment-flow)
2. [Before you begin](#before-you-begin)
3. [Create/Prepare Your Repository in 10gen](#createprepare-your-repository-in-10gen)
4. [One-time workstation and access setup](#one-time-workstation-and-access-setup)
5. [Choose deployment names](#choose-deployment-names)
6. [Prepare the application](#prepare-the-application)
7. [Configure runtime values and secrets](#configure-runtime-values-and-secrets)
8. [Configure Drone CI/CD](#configure-drone-cicd)
9. [Deploy](#deploy)
10. [Verify the release](#verify-the-release)
11. [Operate and roll back](#operate-and-roll-back)
12. [Troubleshooting](#troubleshooting)
13. [Command reference](#command-reference)

---

## Deployment flow

```text
Push to the configured Git branch
        |
        v
Drone builds the Docker image with Kaniko
        |
        v
Image is published to AWS ECR
        |
        v
Drone upgrades the Helm release in namespace sa-demo
        |
        v
Kubernetes starts the pod and injects runtime secrets
        |
        v
Kanopy ingress exposes <app-name>.sa-demo.staging.corp.mongodb.com
```

Kanopy is responsible for running the container. Your repository remains
responsible for:

- a production-safe `Dockerfile`;
- a `.drone.yml` pipeline;
- a Helm values file such as `kanopy/staging.yaml`;
- creating the referenced Kubernetes Secret before the first deployment; and
- application-level health and functional verification after deployment.

---

## Before you begin

### Access and repository requirements

- Connect to the MongoDB VPN/Zero Trust network.
- Use a repository in the `10gen` GitHub organization.
- For a private repository, add `@everyone` with at least read access so Drone
  can list it.
- Request membership in the MANA group associated with the `sa-demo` namespace and
  wait for approval.
- Know which Git branch should deploy. Do not assume it is `main`; it must
  match the `trigger.branch` value in `.drone.yml`.

### Local tools

| Tool | Required for |
|---|---|
| `kubectl` | Kubernetes access, secrets, inspection, and restarts |
| `kanopy-oidc` | Okta-based authentication to Kanopy |
| `git` | Source control and deployment trigger |
| `curl` | Post-deployment HTTP checks |
| Docker | Local image validation |
| `k9s` | Optional terminal UI for Kubernetes |
| Helm | Optional local chart inspection; Drone performs the deployment |
| `jq` | Inspect JSON and Secret key names without exposing values |

Install common macOS tools:

```bash
brew install kubectl helm jq
brew install derailed/k9s/k9s # optional
```

The exact `kanopy-oidc` installation and verification steps are included under
[One-time workstation and access setup](#one-time-workstation-and-access-setup).

---

## Create/Prepare Your Repository in 10gen

Kanopy's Drone integration expects the source repository to be available in the
`10gen` GitHub organization.

### 1. Create or transfer the repository

If the repository does not already exist in `10gen`, create it through the
current MANA repository-provisioning workflow:

- https://mana.corp.mongodb.com/operations/61a3e059f29b988eeef4f419

### Important: Drone visibility

For a private repository, add the **`@everyone` team with at least read access**.
Without this access, Drone will not see or list the repository, even after
selecting **Sync** in Drone.

When creating the repository through MANA, select **Add to Everyone Teams**. If
the repository already exists, add `@everyone` through the repository's GitHub
team-access settings before attempting Drone activation.

Adding `@everyone` makes the repository visible to MongoDB employees covered by
that team. Before granting access, review the entire repository and its Git
history for secrets, credentials, customer data, personal data, logs, local
databases, and other restricted material.

The resulting remote should use this form:

```text
git@github.com:10gen/<repository-name>.git
```

Confirm the configured remote:

```bash
git remote -v
```

If the remote must be updated:

```bash
git remote set-url origin git@github.com:10gen/<repository-name>.git
```

### 2. Prepare the repository contents

Before the first push:

- add a `.gitignore` and `.dockerignore`;
- remove `.env` files, credentials, tokens, logs, local databases, and generated
  output from the staged change;
- confirm no secret has already entered Git history;
- add the production `Dockerfile`, `.drone.yml`, and environment-specific
  Kanopy values file;
- choose the deployment branch and use the same branch in
  `.drone.yml` under `trigger.branch`; and
- use a lowercase application name for the ECR repository, Helm release,
  Kubernetes Secret, and ingress host.

Review tracked and staged files:

```bash
git status --short
git ls-files
git diff --cached
```

### 3. Push and confirm Drone visibility

Push the repository to `10gen`:

```bash
git push --set-upstream origin <deployment-branch>
```

Then:

1. Open https://drone.corp.mongodb.com.
2. Select **Sync** if the repository is not listed.
3. Search for `10gen/<repository-name>`.
4. Activate the repository.

If Drone still cannot find it, verify the repository's organization/team access
and specifically confirm that **`@everyone` has at least read access**. Then
select **Sync** again and confirm that the authenticated Drone user can see the
repository in GitHub. Do not work around missing visibility by copying
credentials into the pipeline.

---

## One-time workstation and access setup

### 1. Obtain MANA access to the `sa-demo` namespace

1. Open https://mana.corp.mongodbgov.com.
2. Search for the MANA group associated with the `sa-demo` Kanopy namespace.
3. Request membership and wait for approval.
4. Connect to the MongoDB VPN/Zero Trust network.

Access is ready only when this command returns `yes` after authentication:

```bash
kubectl auth can-i get pods --namespace=sa-demo
```

If you do not know which MANA group owns `sa-demo`, use the support/contact link in
the Kanopy documentation rather than requesting an unrelated group.

### 2. Install `kanopy-oidc`

1. Open the internal setup instructions:
   https://kanopy.corp.mongodb.com/docs/configuration/kubeconfig/
2. Download the macOS binary for your processor from:
   https://github.com/kanopy-platform/kanopy-oidc/releases
3. Rename the downloaded binary to `kanopy-oidc`.
4. Make it executable and move it onto your `PATH`:

```bash
chmod +x ~/Downloads/kanopy-oidc
sudo mv ~/Downloads/kanopy-oidc /usr/local/bin/kanopy-oidc
kanopy-oidc --help
```

If macOS blocks the downloaded binary, approve it in **System Settings →
Privacy & Security**, then run `kanopy-oidc --help` again.

Create `$HOME/.kanopy/config.yaml` using the exact domain, issuer, connector,
cluster names, and client secret shown in the current internal Kanopy
documentation. Do not copy a client secret from an old guide or another user.

Confirm the file exists without printing its secret:

```bash
test -f "$HOME/.kanopy/config.yaml" \
  && echo "kanopy-oidc config found" \
  || echo "missing $HOME/.kanopy/config.yaml"
```

### 3. Authenticate with Kanopy

Generate a staging kubeconfig, then log in:

```bash
mkdir -p ~/.kube
export KUBECONFIG=~/.kube/config.staging

kanopy-oidc kube setup staging > "$KUBECONFIG"
kanopy-oidc kube login
```

If `kube setup staging` is not accepted by your installed version, run
`kanopy-oidc kube setup --help` and use the staging-cluster syntax it displays.
Do not hand-edit authentication tokens into kubeconfig.

### 4. Select the cluster and namespace

```bash
kubectl config get-contexts
kubectl config use-context api.staging.corp.mongodb.com
kubectl config set-context --current --namespace=sa-demo
```

Confirm where subsequent commands will run:

```bash
kubectl config current-context
kubectl config view --minify --output 'jsonpath={..namespace}'; echo
kubectl auth can-i get pods --namespace=sa-demo
kubectl get pods --namespace=sa-demo
```

Stop here if the context is not staging, the namespace is not `sa-demo`, or access
is denied. Running secret or rollout commands against the wrong context is a
high-impact mistake.

### 5. Refresh an expired login

When `kubectl` starts returning authentication errors:

```bash
export KUBECONFIG=~/.kube/config.staging
kubectl config use-context api.staging.corp.mongodb.com
kanopy-oidc kube login
kubectl auth can-i get pods --namespace=sa-demo
```

### 6. Multiple clusters

If you also use production, keep separate kubeconfig files:

```bash
export KUBECONFIG=~/.kube/config.staging:~/.kube/config.prod
kubectl config get-contexts
```

Always select and verify the intended context before a write:

```bash
kubectl config use-context api.staging.corp.mongodb.com
kubectl config current-context
```

---

## Choose deployment names

Pick names once and use them consistently. Complete this worksheet before
editing configuration:

| Variable | Rule | Example |
|---|---|---|
| `<repository-name>` | Existing repository name in `10gen` | `inventory-api` |
| `<app-name>` | Lowercase DNS-safe name; letters, numbers, and hyphens | `inventory-api` |
| `<deployment-branch>` | Branch that should trigger deployment | `main` |
| `<namespace>` | Kubernetes namespace granted through MANA | `sa-demo` |
| `<secret-name>` | Usually `<app-name>-secret` | `inventory-api-secret` |
| `<deployment-name>` | Discover after first deploy; do not guess | `inventory-api-web-app` |
| `<host>` | `<app-name>.<namespace>.staging.corp.mongodb.com` | `inventory-api.sa-demo.staging.corp.mongodb.com` |

For the examples below:

```bash
export APP_NAME=inventory-api
export DEPLOYMENT_BRANCH=main
export NAMESPACE=sa-demo
export APP_HOST="${APP_NAME}.${NAMESPACE}.staging.corp.mongodb.com"
export SECRET_NAME="${APP_NAME}-secret"
```

Shell variables only apply to the current terminal. Replace placeholders in
committed YAML with literal project values; Drone and Helm do not automatically
read these local shell variables.

Check that the proposed release and host are not already in use:

```bash
kubectl get deployments,services,ingresses --namespace="$NAMESPACE" \
  | grep -F "$APP_NAME" || true
```

No output is expected for a new application. If matching resources exist,
determine who owns them before continuing; do not deploy over an existing
release merely because the name looks reusable.

---

## Prepare the application

### 1. Confirm the application is suitable for Kubernetes

Before writing deployment files, confirm:

- the application is a long-running HTTP process;
- it listens on `0.0.0.0` and a configurable port;
- it exits non-zero when required startup configuration is invalid;
- it handles `SIGTERM` and stops accepting work before process exit;
- database and third-party service credentials come from environment variables;
- required databases permit connections from Kanopy;
- the application does not depend on files stored only inside the container;
  and
- a lightweight health endpoint is available or the root route reliably
  returns success.

Container filesystems and pod-local upload directories are ephemeral. A restart,
rollout, reschedule, or scale-out can lose or split local data. Store durable
state in an external service such as MongoDB or object storage. If the
application truly needs a persistent volume, inspect the `mongodb/web-app`
chart values and Kanopy documentation before deployment:

```bash
helm show values mongodb/web-app --version <chart-version> \
  | less
```

If the pinned chart does not expose a documented persistence configuration,
do not improvise a volume in `staging.yaml`; open the support/contact link at
https://kanopy.corp.mongodb.com/docs and confirm the supported storage pattern.

For databases and external APIs, verify network and authentication requirements
before deployment. A healthy pod cannot compensate for an IP allowlist, private
endpoint, DNS, TLS, or credential policy that excludes the Kanopy environment.

### 2. Create a production-safe Dockerfile

The container must listen on the same port configured in Helm values. The
following is a Node/Express example; applications in other languages should use
the equivalent production runtime and dependency-locking mechanism:

```dockerfile
FROM node:22-alpine AS base

FROM base AS deps
WORKDIR /app
COPY package*.json ./
RUN npm ci --omit=dev

FROM base AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV PORT=80
RUN addgroup --system --gid 1001 nodejs
RUN adduser --system --uid 1001 appuser
COPY --from=deps /app/node_modules ./node_modules
COPY public ./public
COPY src ./src
COPY package.json package-lock.json ./
RUN mkdir -p uploads
USER appuser
EXPOSE 80
CMD ["node", "src/server.js"]
```

Adapt copied paths and the start command to your application. Keep these
properties:

- install dependencies reproducibly with the lockfile;
- omit development dependencies from the runtime image;
- run as a non-root user;
- listen on `0.0.0.0`, not only `localhost`;
- read secrets at runtime, never bake real values into the image; and
- write only to paths owned by the runtime user.

For frameworks that need a build stage, pass only non-sensitive build
configuration. Do not add real secret values as Docker `ENV` or `ARG`
instructions because image history can expose them.

### 3. Add a `.dockerignore`

At minimum:

```text
node_modules
npm-debug.log
.env
.git
uploads/*
!uploads/.gitkeep
```

Also exclude logs, test output, local databases, editor files, and generated
artifacts that the runtime does not need.

### 4. Validate locally

Use the repository's existing checks and start the exact production image:

```bash
npm test
docker build -t <app-name>:local .
docker run --rm -p 8080:80 --env-file .env <app-name>:local
curl --fail --show-error http://localhost:8080/
```

Verify that the container:

- starts without source-mounted files;
- serves requests through the mapped port;
- reaches required databases/services using test credentials;
- writes logs to stdout/stderr; and
- stops cleanly when interrupted.

Do not add dummy secrets to source control merely to make the image build.
If the application validates secrets during module import, refactor validation
to happen at runtime startup instead of at image-build time.

---

## Configure runtime values and secrets

### 1. Create `kanopy/staging.yaml`

```yaml
replicaCount: 1

service:
  targetPort: 80

resources:
  requests:
    cpu: 100m
    memory: 256Mi
  limits:
    cpu: 500m
    memory: 512Mi

env:
  APP_BASE_URL: "https://<app-name>.sa-demo.staging.corp.mongodb.com"

envSecrets:
  MY_SECRET_VAR: <app-name>-secret
  ANOTHER_SECRET: <app-name>-secret
```

Use `env` for non-sensitive configuration and `envSecrets` for values sourced
from a Kubernetes Secret. Every key listed under `envSecrets` must exist in the
named Secret before the pod starts.

The `mongodb/web-app` chart uses `service.targetPort`; do not substitute an
unsupported `containerPort` value.

### 2. Create or update the application Secret safely

Generate sensitive values locally, then send the complete Secret definition to
Kubernetes:

```bash
kubectl create secret generic <app-name>-secret \
  --namespace=sa-demo \
  --from-literal=MY_SECRET_VAR='actual-value' \
  --from-literal=JWT_SECRET="$(openssl rand -hex 32)" \
  --dry-run=client -o yaml \
  | kubectl apply -f -
```

Important:

- Confirm the Kubernetes context and namespace immediately before this command.
- Include the complete set of keys expected by the application.
- Use double quotes around `$(openssl ...)` so the command is evaluated.
- Never paste real values into Git, Drone configuration, tickets, or chat.
- Avoid `kubectl delete secret` followed by `kubectl create secret`; the gap can
  prevent new pods from starting.
- Updating a Secret does not change environment variables inside existing
  pods. Restart the workload after rotation.
- Avoid entering sensitive literals directly in a shared shell session because
  they may be retained in shell history. For a value that must be typed, read it
  without echoing or placing it in the command history:

```bash
read -s "MY_SECRET_VAR?Enter MY_SECRET_VAR: "; echo
kubectl create secret generic <app-name>-secret \
  --namespace=sa-demo \
  --from-literal=MY_SECRET_VAR="$MY_SECRET_VAR" \
  --dry-run=client -o yaml \
  | kubectl apply -f -
unset MY_SECRET_VAR
```

Include every required key in the actual apply command; this short example
demonstrates safe input handling, not a complete application Secret.

Check key names without revealing values:

```bash
kubectl get secret <app-name>-secret \
  --namespace=sa-demo \
  -o jsonpath='{.data}' | jq 'keys'
```

Restart after updating:

```bash
kubectl get deployments --namespace=sa-demo
kubectl rollout restart deployment/<deployment-name> --namespace=sa-demo
kubectl rollout status deployment/<deployment-name> --namespace=sa-demo --timeout=5m
```

Do not assume the deployment name. Confirm it with `kubectl get deployments`.

### 3. Optional ingress authorization

To restrict the application to a MANA group:

```yaml
ingress:
  enabled: true
  annotations:
    kanopy.corp.mongodb.com/authorization-group: "your-mana-group-name"
```

Without an authorization group, the application may be reachable by anyone
who can access the internal network. Confirm the intended audience.

---

## Configure Drone CI/CD

### 1. Add `.drone.yml`

This pattern matches the successfully deployed application:

```yaml
kind: pipeline
type: kubernetes
name: default

trigger:
  branch:
    - main

steps:
  - name: publish
    image: plugins/kaniko-ecr
    settings:
      create_repository: true
      registry: 795250896452.dkr.ecr.us-east-1.amazonaws.com
      repo: sa-demo/<app-name>
      tags:
        - git-${DRONE_COMMIT_SHA:0:7}
        - latest
      access_key:
        from_secret: ecr_access_key
      secret_key:
        from_secret: ecr_secret_key
    when:
      event: [push]

  - name: deploy-staging
    image: public.ecr.aws/kanopy/drone-helm:v3
    settings:
      chart: mongodb/web-app
      chart_version: 4.24.3
      add_repos: [mongodb=https://10gen.github.io/helm-charts]
      namespace: sa-demo
      release: <app-name>
      values_files: ["kanopy/staging.yaml"]
      values: image.tag=git-${DRONE_COMMIT_SHA:0:7},image.repository=795250896452.dkr.ecr.us-east-1.amazonaws.com/sa-demo/<app-name>,ingress.enabled=true,ingress.hosts[0]=<app-name>.sa-demo.staging.corp.mongodb.com
      api_server: https://api.staging.corp.mongodb.com
      kubernetes_token:
        from_secret: staging_kubernetes_token
    when:
      event: [push]
```

Confirm that the pinned chart version exists before copying it into a new
project:

```bash
helm repo add mongodb https://10gen.github.io/helm-charts
helm repo update
helm search repo mongodb/web-app --versions
```

Compare the versions returned by `helm search` with the version shown in the
Kanopy deployment examples at https://kanopy.corp.mongodb.com/docs. Put that
exact version in `.drone.yml`; do not use an unpinned range. Pinning makes
deployment behavior reproducible, but it also means the repository must
deliberately adopt chart updates.

Key details:

| Setting | Requirement |
|---|---|
| `trigger.branch` | Must be the branch you actually push to deploy |
| ECR `repo` | Lowercase; use `sa-demo/<app-name>` |
| `release` | Stable Helm release name |
| `namespace` | `sa-demo` for this deployment |
| `service.targetPort` | Must match the container's listening port |
| image tag | Use commit-specific tags for traceability and rollback |
| ingress host | `<app-name>.sa-demo.staging.corp.mongodb.com` |

Do not derive the ECR repository from `${DRONE_REPO_NAME}` if the GitHub
repository can contain uppercase characters; ECR repository names must be
lowercase.

### 2. Activate the repository

1. Open https://drone.corp.mongodb.com.
2. Sync repositories if the project is missing.
3. Activate the repository.
4. Open repository settings and add the required Drone secrets.
5. Keep the **Pull Request** exposure option disabled for sensitive secrets.

Required Drone secrets for the example pipeline:

- `staging_kubernetes_token`
- `ecr_access_key`
- `ecr_secret_key`

In the `sa-demo` namespace, retrieve the Drone credentials from the `tiller-token`
and `ecr` Kubernetes Secrets. First confirm that the objects and expected keys
exist without printing their values:

```bash
kubectl get secret tiller-token ecr --namespace=sa-demo
kubectl get secret tiller-token --namespace=sa-demo -o jsonpath='{.data}' | jq 'keys'
kubectl get secret ecr --namespace=sa-demo -o jsonpath='{.data}' | jq 'keys'
```

If the key names are `token`, `ecr_access_key`, and `ecr_secret_key`, copy each
value directly into the matching Drone repository secret:

```bash
kubectl get secret tiller-token --namespace=sa-demo \
  -o jsonpath='{.data.token}' | base64 --decode; echo

kubectl get secret ecr --namespace=sa-demo \
  -o jsonpath='{.data.ecr_access_key}' | base64 --decode; echo

kubectl get secret ecr --namespace=sa-demo \
  -o jsonpath='{.data.ecr_secret_key}' | base64 --decode; echo
```

Run these only in a private terminal, paste the values immediately into Drone,
and clear the terminal afterward. Do not redirect them to files. If the Secrets
or keys do not exist, stop. Reconfirm that the context is staging, the namespace
is `sa-demo`, and your MANA membership is approved. If those are correct, use the
support/contact link at https://kanopy.corp.mongodb.com/docs; do not invent
credentials or reuse credentials from another namespace.

---

## Deploy

### First deployment checklist

Before pushing:

- [ ] `kubectl` context is staging and namespace is `sa-demo`.
- [ ] The application Secret exists and contains every `envSecrets` key.
- [ ] The Docker image builds locally.
- [ ] Existing tests pass.
- [ ] `.drone.yml` points to the intended branch, release, repository, host,
      values file, and namespace.
- [ ] The application listens on the configured target port.
- [ ] The application stores durable data outside the container.
- [ ] Required databases and external APIs accept traffic from Kanopy.
- [ ] The ingress authorization policy matches the intended audience.
- [ ] No `.env`, credentials, logs, or local artifacts are staged.

Review what will be pushed:

```bash
git status --short
git diff --cached
```

Push the branch configured in `.drone.yml`:

```bash
git push origin main
```

Drone should:

1. build the image;
2. publish `sa-demo/<app-name>:git-<short-sha>` to ECR;
3. run the Helm upgrade; and
4. start new pods using the values and referenced Secret.

Watch the Drone build before assuming the release succeeded:

- https://drone.corp.mongodb.com

---

## Verify the release

A green Drone pipeline proves that Helm completed; it does not prove the
application is usable. Verify all layers.

### 1. Kubernetes rollout

```bash
kubectl get deployments,pods --namespace=sa-demo
kubectl rollout status deployment/<deployment-name> --namespace=sa-demo --timeout=5m
kubectl get events --namespace=sa-demo --sort-by='.lastTimestamp'
```

Expected pod status is `Running` with every container ready (for example
`2/2`). A pod can be `Running` while the application is still failing, so
continue with logs and HTTP checks.

### 2. Logs

```bash
kubectl logs deployment/<deployment-name> --namespace=sa-demo --tail=200
```

If the pod has multiple containers:

```bash
kubectl get pod <pod-name> \
  --namespace=sa-demo \
  -o jsonpath='{.spec.containers[*].name}'; echo
kubectl logs <pod-name> --container=<app-container> --namespace=sa-demo --tail=200
```

Look for configuration errors, database connectivity errors, restart loops,
and startup validation failures.

### 3. HTTP and functional smoke tests

```bash
curl --fail --show-error \
  https://<app-name>.sa-demo.staging.corp.mongodb.com/
```

Then test at least one representative user journey:

- load the application through the ingress;
- log in;
- perform a read that reaches the database;
- perform one safe write if the release changes writes; and
- verify a critical role-specific path.

For authenticated corporate ingress, an unauthenticated `curl` may return an
Okta page rather than the application. In that case, verify through an
authenticated browser on VPN and use Kubernetes logs for server-side evidence.

### 4. Verify deployed revision

```bash
kubectl get deployment <deployment-name> \
  --namespace=sa-demo \
  -o jsonpath='{.spec.template.spec.containers[*].image}'; echo
```

Confirm the image tag matches the Git commit that Drone built.

### 5. Definition of done

The deployment is complete only when all of the following are true:

- [ ] Drone's publish and deploy steps succeeded.
- [ ] The Kubernetes rollout completed within the timeout.
- [ ] Every pod container is ready and restart counts are stable.
- [ ] Startup logs contain no configuration or connectivity errors.
- [ ] The deployed image tag matches the intended Git commit.
- [ ] The application loads through its Kanopy ingress.
- [ ] A real database-backed read succeeds.
- [ ] One safe, representative write succeeds when the application supports
      writes.
- [ ] Authorization behaves correctly for at least one permitted and one
      unpermitted user or role.
- [ ] Another operator can find the repository, Drone pipeline, application
      URL, Kubernetes namespace/release, and rollback procedure.

---

## Operate and roll back

### Routine deployment checklist

For subsequent releases:

1. Pull and confirm the intended deployment branch.
2. Run targeted tests and the production image build.
3. Review staged files for secrets and generated artifacts.
4. Push the branch configured in `.drone.yml`.
5. Watch Drone through publish and deploy.
6. Confirm rollout status, logs, deployed image tag, and a functional flow.

### Roll back

If the new release is unhealthy:

```bash
kubectl rollout history deployment/<deployment-name> --namespace=sa-demo
kubectl rollout undo deployment/<deployment-name> --namespace=sa-demo
kubectl rollout status deployment/<deployment-name> --namespace=sa-demo --timeout=5m
```

After rollback, verify the image tag, logs, and application behavior again.

Because Drone deploys through Helm, a later pipeline can replace a manual
`kubectl rollout undo`. Make the rollback persistent by reverting the bad Git
commit (or restoring the last known-good configuration), pushing the configured
deployment branch, and watching Drone deploy that revision. Do not repeatedly
restart a crash-looping workload without correcting its configuration or image.

### Secret rotation

1. Generate new values locally.
2. Apply a complete Secret manifest without deleting the live Secret.
3. Restart the deployment.
4. Wait for rollout completion.
5. Test login and other secret-dependent behavior.

Rotating session-signing secrets logs users out. Schedule that change
deliberately.

---

## Troubleshooting

| Symptom | Likely cause | What to check |
|---|---|---|
| Drone cannot find the repository | `@everyone` lacks read access, or Drone has not synced since access changed | Add `@everyone` with at least read access, then select **Sync** and **Activate** in Drone |
| Pipeline does not run | Branch/event does not match trigger | `trigger.branch`, pushed branch, and `when.event` |
| ECR rejects repository name | Uppercase or invalid repository path | Use lowercase `sa-demo/<app-name>` |
| Image builds locally but not in Drone | Missing files, architecture assumptions, or build-time config | `.dockerignore`, Dockerfile paths, Drone build log |
| `CreateContainerConfigError` | Missing Secret or missing key | `kubectl describe pod`; compare `envSecrets` to Secret keys |
| Pod crash-loops immediately | Startup validation or runtime exception | Current and previous logs: `kubectl logs ... --previous` |
| Pod is running but ingress fails | Port, service, or ingress mismatch | Container `PORT`, `service.targetPort`, ingress host |
| App cannot connect to its database | Network policy, IP allowlist, private endpoint, TLS, or credentials | Database access policy, DNS, connection string, pod logs |
| Data or uploads disappear after rollout | Application wrote durable data to the container filesystem | Move state to a database/object store; if a volume is required, inspect `helm show values mongodb/web-app --version <chart-version>` and confirm support in Kanopy docs |
| App shows an Okta page to `curl` | Corporate ingress requires authentication | Test in an authenticated browser on VPN |
| App URL works but behavior is stale | Old image/tag or rollout incomplete | Deployed image tag, rollout status, browser cache |
| Updated Secret has no effect | Pods retain old environment variables | Restart deployment and wait for rollout |
| `kubectl` accesses `default` namespace | Namespace not selected | Add `--namespace=sa-demo` or set current context namespace |
| `kubectl` authentication fails | OIDC session expired | `kanopy-oidc kube login` |
| Cannot list pods in `sa-demo` | MANA/RBAC access missing | Request namespace access; verify with `kubectl auth can-i` |
| Deployment exceeds resources | Requests/limits too low | Pod events, OOMKilled status, memory/CPU telemetry |

Useful diagnostics:

```bash
kubectl get pods --namespace=sa-demo
kubectl describe pod <pod-name> --namespace=sa-demo
kubectl logs <pod-name> --namespace=sa-demo --tail=200
kubectl logs <pod-name> --namespace=sa-demo --previous --tail=200
kubectl get events --namespace=sa-demo --sort-by='.lastTimestamp'
```

---

## Command reference

```bash
# Context and authorization
kubectl config get-contexts
kubectl config use-context api.staging.corp.mongodb.com
kubectl config set-context --current --namespace=sa-demo
kubectl auth can-i get pods --namespace=sa-demo

# Resources and rollout
kubectl get deployments,pods --namespace=sa-demo
kubectl rollout status deployment/<deployment-name> --namespace=sa-demo --timeout=5m
kubectl rollout history deployment/<deployment-name> --namespace=sa-demo
kubectl rollout undo deployment/<deployment-name> --namespace=sa-demo

# Logs and events
kubectl logs deployment/<deployment-name> --namespace=sa-demo --tail=200
kubectl get events --namespace=sa-demo --sort-by='.lastTimestamp'

# Secret key names (does not print values)
kubectl get secret <app-name>-secret \
  --namespace=sa-demo \
  -o jsonpath='{.data}' | jq 'keys'

# Apply a Secret without a delete/recreate gap
kubectl create secret generic <app-name>-secret \
  --namespace=sa-demo \
  --from-literal=KEY='value' \
  --dry-run=client -o yaml \
  | kubectl apply -f -

# Application check
curl --fail --show-error \
  https://<app-name>.sa-demo.staging.corp.mongodb.com/
```

### Internal resources

| Resource | URL |
|---|---|
| Drone CI/CD | https://drone.corp.mongodb.com |
| Kanopy documentation | https://kanopy.corp.mongodb.com/docs |
| Kanopy kubeconfig setup | https://kanopy.corp.mongodb.com/docs/configuration/kubeconfig/ |
| MANA | https://mana.corp.mongodbgov.com |
| MongoDB Helm charts | https://10gen.github.io/helm-charts |