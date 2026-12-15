import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from agent_work.quick_filters import save_filters
from agent_work.store import Store


class FilterCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.cli("init", "--local")
        self.store = Store(self.project["db_path"])

    def cli(self, *args, data=None, ok=True):
        result = subprocess.run([sys.executable, "-m", "agent_work", "--workspace", str(self.root), *args],
                                env=dict(os.environ, AGENT_WORK_HOME=str(self.root / "state")),
                                input=json.dumps(data) if data is not None else "", text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return json.loads(result.stdout if ok else result.stderr)

    def test_shortcuts(self):
        old = dict(version=0, api=False, external=False, tags=[{"tag": "before", "label": "first"}])
        save_filters(self.store, old)
        pinned = self.cli("filter", "pin", " Triage ", "--label", "Inbox")
        self.assertEqual(pinned, dict(old, version=2, tags=old["tags"] + [{"tag": "Triage", "label": "Inbox"}]))
        self.assertEqual(self.cli("filter", "pin", "TRIAGE"), pinned)
        self.assertEqual(self.cli("filter", "unpin", "missing"), pinned)
        self.cli("filter", "pin", "other", "--label", "inbox", ok=False)
        self.cli("filter", "pin", "invalid,tag", ok=False)
        self.cli("filter", "pin", "triage", "--label", " ", ok=False)
        self.assertEqual(self.cli("filter", "list"), pinned)
        changed = self.cli("filter", "pin", "triage", "--label", " New ")
        self.assertEqual(changed["tags"][1], {"tag": "Triage", "label": "New"})
        self.assertEqual(self.cli("filter", "unpin", "TRIAGE"), dict(old, version=4))
        self.assertEqual(self.store.all(), [])

    def test_task_tags(self):
        task = self.cli("task", "add", "sample", "--tag", "Triage", "--tag", "test",
                        "--json", "-", "--full", data={"tags": ["legacy", "triage"]})["task"]
        self.assertEqual(task["tags"], ["legacy", "triage", "test"])
        self.assertEqual(self.cli("filter", "list")["tags"], [])
        self.cli("filter", "pin", "Triage")
        self.cli("filter", "unpin", "Triage")
        self.assertEqual(self.store.all(), [task])
        for invalid in (["bad,name"], "bad", [str(i) for i in range(20)]):
            self.cli("task", "add", "invalid", "--tag", "new", "--json", "-", data={"tags": invalid}, ok=False)
        self.assertEqual(self.store.all(), [task])

    def test_archived(self):
        self.cli("project", "archive", "--version", "1")
        self.assertEqual(self.cli("filter", "list")["version"], 0)
        self.assertEqual(self.cli("filter", "pin", "Triage", ok=False)["status"], 409)
