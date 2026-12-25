import base64
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


spec = importlib.util.spec_from_file_location(
    "lockfiles", Path(__file__).with_name("update-dependabot-lockfiles.py")
)
lockfiles = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lockfiles)

PATH = "src/project/packages.lock.json"
CONTENT = b'{"version": 1, "dependencies": {}}'
PR = {
    "number": 148,
    "state": "open",
    "user": {"login": "dependabot[bot]"},
    "head": {"repo": {"full_name": "owner/repo"}, "sha": "head", "ref": "dependabot/nuget/example"},
    "base": {"repo": {"full_name": "owner/repo"}},
}
ENV = {
    "HEAD_SHA": "head",
    "HEAD_REF": "dependabot/nuget/example",
    "GITHUB_REPOSITORY": "owner/repo",
}


class LockFileWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.archive = Path(self.temp.name, "artifact.zip")
        self.write_payload({PATH: base64.b64encode(CONTENT).decode()})

    def write_payload(self, payload, name="nuget-lockfiles.json"):
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr(name, json.dumps(payload))

    def run_main(self, api):
        with patch.dict(os.environ, ENV), patch.object(sys, "argv", ["script", str(self.archive)]):
            with patch.object(lockfiles, "api", side_effect=api):
                lockfiles.main()

    def test_rejects_unexpected_artifact_and_path(self):
        self.write_payload({}, "../nuget-lockfiles.json")
        with self.assertRaises(ValueError):
            lockfiles.read_locks(self.archive)
        self.write_payload({"../packages.lock.json": base64.b64encode(CONTENT).decode()})
        with self.assertRaises(ValueError):
            lockfiles.read_locks(self.archive)

    def test_rejects_stale_pull_request_before_writing(self):
        stale = {**PR, "head": {**PR["head"], "sha": "new-head"}}
        calls = []

        def api(method, path, data=None):
            calls.append(method)
            return [stale]

        with self.assertRaises(ValueError):
            self.run_main(api)
        self.assertEqual(calls, ["GET"])

    def test_commits_only_changed_lock_files(self):
        calls = []

        def api(method, path, data=None):
            calls.append((method, path, data))
            if path.startswith("pulls?"):
                return [PR]
            if path == "pulls/148":
                return PR
            if path.startswith("git/trees/head?"):
                return {"sha": "base-tree", "truncated": False, "tree": [
                    {"path": PATH, "type": "blob", "mode": "100644", "sha": "old-blob"}
                ]}
            if path == "git/blobs":
                return {"sha": "new-blob"}
            if path == "git/trees":
                return {"sha": "new-tree"}
            if path == "git/commits":
                return {"sha": "new-commit"}
            return {}

        self.run_main(api)
        tree = next(data for _, path, data in calls if path == "git/trees")
        self.assertEqual(tree["tree"], [{"path": PATH, "mode": "100644", "type": "blob", "sha": "new-blob"}])
        commit = next(data for _, path, data in calls if path == "git/commits")
        self.assertEqual(commit["parents"], ["head"])
        self.assertEqual(calls[-1], ("PATCH", "git/refs/heads/dependabot/nuget/example",
                                    {"sha": "new-commit", "force": False}))

    def test_no_commit_when_lock_files_are_unchanged(self):
        def api(method, path, data=None):
            if path.startswith("pulls?"):
                return [PR]
            if path.startswith("git/trees/head?"):
                return {"sha": "base-tree", "truncated": False, "tree": [
                    {"path": PATH, "type": "blob", "mode": "100644", "sha": "same-blob"}
                ]}
            if path == "git/blobs":
                return {"sha": "same-blob"}
            self.fail(f"Unexpected API call: {method} {path}")

        self.run_main(api)


if __name__ == "__main__":
    unittest.main()
