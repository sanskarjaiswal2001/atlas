import tempfile
import unittest
from pathlib import Path

from atlas_context.graph import Graph, ingest


class DeltaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite"
        self.load([["job:a", "depends_on", "tool:b"],
                   ["tool:b", "depends_on", "tool:c"]])
        self.load([["job:a", "depends_on", "tool:c"]])

    def load(self, facts):
        ingest(self.path, "facts", "demo", {"facts": facts})

    def test_shortcut(self):
        result = Graph(self.path).query("deps", "job:a", since=1)
        self.assertEqual(result["revision"], 2)
        delta = result["delta"]
        self.assertTrue(delta["complete"])
        self.assertEqual([h["id"] for h in delta["removed"]], ["tool:b"])
        change, = delta["changed"]
        self.assertEqual(change["before"]["hops"], 2)
        self.assertEqual(change["after"]["hops"], 1)

    def test_partial(self):
        delta = Graph(self.path).query("deps", "job:a", depth=1, since=1)["delta"]
        self.assertIn("before:depth_limited", delta["issues"])
        self.assertNotIn("removed", delta)
        delta = Graph(self.path).query("impact", "tool:b", since=1)["delta"]
        self.assertIn("after:unknown", delta["issues"])
        self.assertFalse(delta["complete"])

    def test_checkpoint(self):
        graph = Graph(self.path)
        for since in (0, 3):
            with self.assertRaises(ValueError):
                graph.query("deps", "job:a", since=since)
        delta = graph.query("deps", "job:a", since=2)["delta"]
        self.assertTrue(delta["complete"])
        for key in ("added", "removed", "changed"):
            self.assertEqual(delta[key], [])

    def test_cap(self):
        self.load([[f"job:j{i}", "depends_on", "tool:c"] for i in range(101)])
        delta = Graph(self.path).query("impact", "tool:c", since=2)["delta"]
        self.assertIn("after:truncated", delta["issues"])
        self.assertNotIn("added", delta)
