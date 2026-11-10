"""Copy the three sa-demo deployment credentials directly into this app's Drone repo.

Run locally with Python 3. The Drone account token is entered with hidden input,
held only in process memory, and never included in command arguments or files.
"""

import base64
import getpass
import json
from pathlib import Path
import subprocess
import sys
import urllib.error
import urllib.request


SERVER = "https://drone.corp.mongodb.com"
REPOSITORY = "/api/repos/10gen/SA-Context-Knowledge-Graph"
CONTEXT = "api.staging.corp.mongodb.com"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward the account token to a login page or another host.
        return None


def main():
    token = getpass.getpass("Drone account token (hidden, not saved): ").strip()
    if not token:
        raise RuntimeError("No token entered")
    opener = urllib.request.build_opener(NoRedirect())

    def api(method, path, body=None):
        request = urllib.request.Request(
            SERVER + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            method=method,
        )
        try:
            with opener.open(request, timeout=30) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"Drone {method} {path} returned HTTP {exc.code}") from None
        except urllib.error.URLError:
            raise RuntimeError("Cannot reach Drone; check company network access") from None

    repo = api("GET", REPOSITORY)
    if not repo.get("active"):
        raise RuntimeError("Activate the repository in Drone settings before running this command")
    existing = {row["name"] for row in api("GET", REPOSITORY + "/secrets")}

    command = [
        "kubectl", "--kubeconfig", str(Path.home() / ".kube/config.staging"),
        "--context", CONTEXT, "--namespace", "sa-demo", "--request-timeout=20s",
        "get", "secret", "tiller-token", "ecr", "-o", "json",
    ]
    result = subprocess.run(command, text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError("Cannot read staging namespace credentials; check Kanopy login and access")
    objects = {row["metadata"]["name"]: row["data"] for row in json.loads(result.stdout)["items"]}
    sources = {
        "staging_kubernetes_token": ("tiller-token", "token"),
        "ecr_access_key": ("ecr", "ecr_access_key"),
        "ecr_secret_key": ("ecr", "ecr_secret_key"),
    }
    # Validate the complete source set before changing Drone.
    values = {
        name: base64.b64decode(objects[secret][key], validate=True).decode()
        for name, (secret, key) in sources.items()
    }
    if not all(values.values()):
        raise RuntimeError("A required namespace credential is empty")
    for name, value in values.items():
        method = "PATCH" if name in existing else "POST"
        path = REPOSITORY + "/secrets" + ("/" + name if name in existing else "")
        api(method, path, {"name": name, "data": value, "pull_request": False})
        print("Configured:", name, flush=True)
    configured = {row["name"]: row for row in api("GET", REPOSITORY + "/secrets")}
    # Drone omits false boolean fields from its JSON responses (omitempty).
    if not all(
        name in configured and configured[name].get("pull_request", False) is False
        for name in sources
    ):
        raise RuntimeError("Drone secret metadata verification failed")
    print("Verified all three repository secrets; pull-request exposure is disabled.")
    print("Setup complete. Tell Codex to trigger and verify the deployment.")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, KeyError, ValueError, OSError) as exc:
        # Do not emit request/response bodies, credential values, or tracebacks.
        message = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        print("Setup failed:", message, file=sys.stderr)
        sys.exit(1)
