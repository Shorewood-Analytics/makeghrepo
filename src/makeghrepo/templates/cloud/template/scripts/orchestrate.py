"""Public, trusted default-branch control job. No private checkout, code, logs or artifacts."""

import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

API = "https://api.github.com"
TS = "https://api.tailscale.com/api/v2"
REQUIRED = ("MGH_APP_ID", "MGH_APP_INSTALLATION", "MGH_APP_KEY", "MGH_COMPANION_ID",
            "ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def require(ok):
    if not ok:
        raise ValueError("policy")


def send(url, token=None, *, data=None, form=False, method=None):
    headers = {"Accept":"application/json", "User-Agent":"workflow-control"}
    if token:
        headers["Authorization"] = "Bearer " + token
    raw = None
    if data:
        headers["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
        raw = (urllib.parse.urlencode(data) if form else json.dumps(data)).encode()
    request = urllib.request.Request(url, raw, headers, method=method)
    with urllib.request.build_opener(NoRedirect).open(request, timeout=15) as response:
        raw = response.read(262145)
        require(len(raw) <= 262144)
        return json.loads(raw) if raw else {}


def encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def app_jwt(app_id, key):
    now = int(time.time())
    payload = json.dumps({"iat": now-60, "exp": now+300, "iss":app_id}).encode()
    unsigned = encode(b'{"alg":"RS256","typ":"JWT"}') + b"." + encode(payload)
    # Keep the key in an anonymous, in-memory file descriptor. Never put it in argv.
    fd = os.memfd_create("signer")
    try:
        os.write(fd, key.encode())
        os.lseek(fd, 0, 0)
        result = subprocess.run(
            ["/usr/bin/openssl", "dgst", "-sha256", "-sign", f"/proc/self/fd/{fd}"],
            input=unsigned, capture_output=True, check=True, timeout=10, pass_fds=(fd,), env={}
        )
        return (unsigned + b"." + encode(result.stdout)).decode()
    finally:
        os.close(fd)


def service(approved, env):
    url = env["ACTIONS_ID_TOKEN_REQUEST_URL"]
    parsed = urllib.parse.urlsplit(url)
    require(parsed.scheme == "https" and parsed.hostname.endswith(".actions.githubusercontent.com"))
    require(re.fullmatch(r"svc:[a-z][a-z0-9-]{0,54}", approved["service"]))
    require(approved["audience"] and approved["client_id"])
    url += "&" + urllib.parse.urlencode({"audience": approved["audience"]})
    jwt = send(url, env["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])["value"]
    access = send(TS+"/oauth/token-exchange", data={"client_id":approved["client_id"],"jwt":jwt},
                  form=True)["access_token"]
    result = send(TS + "/tailnet/-/vip-services/" + approved["service"], access)
    require(result["name"] == approved["service"] and "tcp:443" in result["ports"])


def verify(env, token, companion):
    public = env["GITHUB_REPOSITORY"]
    public_id = int(env["GITHUB_REPOSITORY_ID"])
    sha = env["GITHUB_SHA"]
    require(re.fullmatch("[a-f0-9]{40}", sha))
    private = send(f"{API}/repositories/{companion}", token)
    require(private["id"] == companion and private["visibility"] == "private"
            and private["full_name"] == public + "-private" and not private["fork"]
            and private["owner"]["login"] == public.split("/")[0])
    base = API + "/repos/" + private["full_name"]
    revision = send(base+"/git/ref/heads/main", token)["object"]["sha"]
    require(re.fullmatch("[a-f0-9]{40}", revision))

    def config(path):
        data = send(base+"/contents/"+path+"?ref="+revision, token)
        require(data["type"] == "file" and data["encoding"] == "base64" and data["size"] <= 8192)
        return json.loads(base64.b64decode(data["content"]))

    binding = config(".makeghrepo/binding.json")
    require(binding == {"schema_version":1,"repository_id":companion,"source_id":public_id})
    policy = config("ops/policy.json")
    require(policy["schema_version"] == 1 and policy["enabled"] is True
            and policy["existing_free_infrastructure"] is True)
    approved = policy["release"]
    name = public.split("/")[1]
    require(approved["asset"] in (name+"-image-arm64.tar", name+"-image-x86_64.tar"))
    require(approved["revision"] == sha and approved["tag"] == "v0.1.0"
            and re.fullmatch("[a-f0-9]{64}", approved["sha256"]))
    source = API + "/repos/" + public
    info = send(source)
    require(info["id"] == public_id and info["visibility"] == "public")
    require(send(source+"/git/ref/heads/main")["object"]["sha"] == sha)
    require(send(source+"/commits/"+approved["tag"])["sha"] == sha)
    release = send(source+"/releases/tags/"+approved["tag"])
    require(not release["draft"] and not release["prerelease"] and release["target_commitish"] == sha)
    matches = [a for a in release["assets"] if a["name"] == approved["asset"]]
    require(len(matches) == 1 and matches[0]["state"] == "uploaded"
            and matches[0]["digest"] == "sha256:"+approved["sha256"])
    service(policy["tailscale"], env)
    if env["REQUEST_DEPLOYMENT"] == "true":
        title = "Deployment request " + sha
        issues = send(base+"/issues?state=all&per_page=100", token)
        require(len(issues) < 100)
        if not any(i["title"] == title for i in issues):
            send(base+"/issues", token, data={
                "title":title, "body":"Approved public artifact digest: " + approved["sha256"]
                + "\nReview private policy at " + revision + " before applying on the tagged host."
            })


def main(env):
    if (env.get("GITHUB_EVENT_NAME") != "workflow_dispatch" or env.get("GITHUB_REF") != "refs/heads/main"
            or env.get("GITHUB_REF_PROTECTED") != "true" or env.get("RUNNER_DEBUG") == "1"
            or env.get("RUNNER_ENVIRONMENT") != "github-hosted"):
        raise SystemExit("A non-debug manual dispatch on protected main is required.")
    missing = [name for name in REQUIRED if not env.get(name)]
    if missing:
        raise SystemExit("Missing environment configuration: " + ", ".join(missing))
    try:
        companion = int(env["MGH_COMPANION_ID"])
        installation = int(env["MGH_APP_INSTALLATION"])
        jwt = app_jwt(int(env["MGH_APP_ID"]), env["MGH_APP_KEY"])
        scopes = {"contents":"read"}
        if env["REQUEST_DEPLOYMENT"] == "true":
            scopes["issues"] = "write"
        grant = send(f"{API}/app/installations/{installation}/access_tokens", jwt,
                     data={"repository_ids":[companion],"permissions":scopes})
        token = grant["token"]
        try:
            require([r["id"] for r in grant["repositories"]] == [companion])
            require({k:v for k,v in grant["permissions"].items() if k != "metadata"} == scopes)
            verify(env, token, companion)
        finally:
            send(API+"/installation/token", token, method="DELETE")
    except Exception:
        # Public logs must not contain response bodies, URLs, private names, tokens or tracebacks.
        print("Verification blocked. Privately inspect the approved policy, identity and release.",
              file=sys.stderr)
        return 1
    print("Verification passed. No new infrastructure was provisioned.")
    return 0


if __name__ == "__main__":
    sys.exit(main(os.environ))
