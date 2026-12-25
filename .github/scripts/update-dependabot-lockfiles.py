import base64
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import zipfile


MAX_ARTIFACT_SIZE = 10 * 1024 * 1024
LOCK_PATH = re.compile(r"(?:[A-Za-z0-9_.-]+/)*packages\.lock\.json\Z")


def api(method, path, data=None):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
        data=json.dumps(data).encode() if data is not None else None,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method=method,
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def read_locks(archive_path):
    if os.path.getsize(archive_path) > MAX_ARTIFACT_SIZE:
        raise ValueError("Lock-file artifact is too large")
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) != 1 or entries[0].filename != "nuget-lockfiles.json":
            raise ValueError("Unexpected artifact contents")
        if entries[0].file_size > MAX_ARTIFACT_SIZE:
            raise ValueError("Lock-file payload is too large")
        locks = json.loads(archive.read(entries[0]), object_pairs_hook=unique_object)
    if not isinstance(locks, dict) or not locks:
        raise ValueError("Expected a nonempty lock-file map")
    result = {}
    for path, content in locks.items():
        if not LOCK_PATH.fullmatch(path) or any(part in (".", "..") for part in path.split("/")):
            raise ValueError(f"Invalid lock-file path: {path}")
        raw = base64.b64decode(content, validate=True)
        document = json.loads(raw, object_pairs_hook=unique_object)
        if not isinstance(document, dict) or document.get("version") not in (1, 2):
            raise ValueError(f"Invalid lock file: {path}")
        result[path] = raw
    return result


def validate_pull_request(pr, head_sha, head_ref, repository):
    if (
        pr["state"] != "open"
        or pr["user"]["login"] != "dependabot[bot]"
        or pr["head"]["repo"]["full_name"] != repository
        or pr["base"]["repo"]["full_name"] != repository
        or pr["head"]["sha"] != head_sha
        or pr["head"]["ref"] != head_ref
        or not head_ref.startswith("dependabot/")
    ):
        raise ValueError("Pull request no longer matches the Dependabot run")


def main():
    head_sha = os.environ["HEAD_SHA"]
    head_ref = os.environ["HEAD_REF"]
    repository = os.environ["GITHUB_REPOSITORY"]
    locks = read_locks(sys.argv[1])
    query = urllib.parse.urlencode({"state": "open", "head": f"{repository.split('/')[0]}:{head_ref}"})
    pull_requests = api("GET", f"pulls?{query}")
    if len(pull_requests) != 1:
        raise ValueError("Expected exactly one open pull request for the branch")
    pr = pull_requests[0]
    validate_pull_request(pr, head_sha, head_ref, repository)
    pr_number = pr["number"]
    tree = api("GET", f"git/trees/{head_sha}?recursive=1")
    if tree["truncated"]:
        raise ValueError("Repository tree is truncated")
    existing = {
        entry["path"]: entry
        for entry in tree["tree"]
        if entry["type"] == "blob" and LOCK_PATH.fullmatch(entry["path"])
    }
    if set(existing) != set(locks):
        raise ValueError("Artifact lock files do not match the pull request")
    if any(entry["mode"] not in ("100644", "100755") for entry in existing.values()):
        raise ValueError("Lock files must be regular files")

    changes = []
    for path, content in locks.items():
        blob = api("POST", "git/blobs", {
            "content": base64.b64encode(content).decode(),
            "encoding": "base64",
        })
        if blob["sha"] != existing[path]["sha"]:
            changes.append({"path": path, "mode": existing[path]["mode"], "type": "blob", "sha": blob["sha"]})
    if not changes:
        print("Lock files are already current")
        return

    new_tree = api("POST", "git/trees", {"base_tree": tree["sha"], "tree": changes})
    commit = api("POST", "git/commits", {
        "message": "Update NuGet lock files",
        "tree": new_tree["sha"],
        "parents": [head_sha],
    })
    validate_pull_request(api("GET", f"pulls/{pr_number}"), head_sha, head_ref, repository)
    api("PATCH", f"git/refs/heads/{head_ref}", {"sha": commit["sha"], "force": False})
    print(f"Updated {len(changes)} lock file(s)")


if __name__ == "__main__":
    main()
