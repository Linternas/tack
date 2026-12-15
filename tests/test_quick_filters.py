from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest

from agent_work.http import BoardServer
from agent_work.quick_filters import read_filters, save_filters
from agent_work.store import BoardError, Store


class QuickFilters(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / "work.sqlite3")
        self.defaults = {"version": 0, "api": True, "external": True, "tags": []}

    def test_project_isolation_and_validation(self):
        readonly = Store(self.store.path, readonly=True)
        self.assertEqual(read_filters(readonly), self.defaults)
        with self.store.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='quick_filters'").fetchone())
        item = {"label": "Triage", "tag": "linear-triage"}
        for invalid in (
            {"api": 1}, {"external": None}, {"version": False}, {"unknown": 1},
            {"tags": [item, dict(item, label=" triage ", tag="other")]},
            {"tags": [item, dict(item, label="other", tag=" LINEAR-TRIAGE ")]},
            {"tags": [dict(item, tag="a,b")]}, {"tags": [dict(item, label=" ")]},
            {"tags": [dict(item, tag="a"*49)]}, {"tags": [1]}, {"tags": [item]*21},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(BoardError):
                save_filters(self.store, {**self.defaults, **invalid})
        saved = save_filters(self.store, dict(self.defaults, api=False,
                                              tags=[{"label":" Triage ", "tag":" linear-triage "}]))
        self.assertEqual(saved, dict(self.defaults, version=1, api=False, tags=[item]))
        self.assertEqual(read_filters(readonly), saved)
        self.assertEqual(read_filters(Store(self.store.path.with_name("another.db"))), self.defaults)
        self.assertEqual(self.store.all(), [])

    def test_concurrent_first_save(self):
        def update(value):
            try:
                save_filters(self.store, dict(self.defaults, api=value))
                return 200
            except BoardError as error:
                return error.status
        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertCountEqual(workers.map(update, [True, False]), [200, 409])
        self.assertEqual(read_filters(self.store)["version"], 1)

    def test_api_and_task_list(self):
        server = BoardServer(("127.0.0.1", 0), self.store)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(path, body=None, origin=None):
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            headers = {"Content-Type": "application/json"}
            if origin:
                headers["Origin"] = origin
            try:
                conn.request("GET" if body is None else "POST", path,
                             None if body is None else json.dumps(body), headers)
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()
        path = "/api/quick-filters"
        self.assertEqual(request(path), (200, self.defaults))
        self.assertEqual(request(path, self.defaults, "https://example.org")[0], 403)
        saved = dict(self.defaults, external=False)
        self.assertEqual(request(path, saved), (200, dict(saved, version=1)))
        self.assertEqual(request(path, self.defaults)[0], 409)
        self.assertEqual(request("/api/tasks")[1]["quick_filters"], dict(saved, version=1))
