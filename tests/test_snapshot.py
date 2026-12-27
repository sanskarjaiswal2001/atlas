import unittest
from atlas_context.snapshot import project


class TestProject(unittest.TestCase):
    def test_shared_network_not_dependency(self):
        from atlas_context.graph import project as graph
        nodes, edges = project([self._row(s, 'p', s, networks=['shared']) for s in ('api', 'db')])
        result = graph('snapshot', 'local', dict(nodes=nodes, edges=edges))
        self.assertEqual(result['edges'], [])
        self.assertEqual(len(result['nodes']), 3)
        edges.append(dict(source='svc:p/api', target='svc:p/db', kind='depends'))
        self.assertEqual(graph('snapshot', 'local', dict(nodes=nodes, edges=edges))['edges'],
                         [('svc:p/api', 'svc:p/db')])

    def test_replica_status_and_network_union(self):
        rows = [self._row('one', 'p', 'api', 'unhealthy', ['a']),
                self._row('two', 'p', 'api', 'healthy', ['a', 'b'])]
        nodes, edges = project(rows)
        self.assertEqual(len(edges), 2)
        self.assertEqual(next(n['status'] for n in nodes if n['kind'] == 'service'), 'unhealthy')

    def _row(self, name, proj, svc, status="running", networks=None):
        return {
            "name": name,
            "project": proj,
            "service": svc,
            "status": status,
            "networks": networks or [],
        }

    def test_replicas_dedup(self):
        rows = [
            self._row("pod-1", "p1", "svcA"),
            self._row("pod-2", "p1", "svcA"),
            self._row("pod-3", "p1", "svcA"),
        ]
        nodes, edges = project(rows)
        svc_nodes = [n for n in nodes if n["id"] == "svc:p1/svcA"]
        self.assertEqual(len(svc_nodes), 1)

    def test_same_service_distinct_projects(self):
        rows = [
            self._row("pod-1", "projA", "sharedSvc"),
            self._row("pod-2", "projB", "sharedSvc"),
        ]
        nodes, edges = project(rows)
        ids = {n["id"] for n in nodes if n["id"].startswith("svc:")}
        self.assertEqual(ids, {"svc:projA/sharedSvc", "svc:projB/sharedSvc"})

    def test_no_extra_row_fields_leak(self):
        rows = [self._row("pod-1", "p1", "svcA")]
        rows[0]["secret"] = "not-for-export"
        nodes, edges = project(rows)
        self.assertNotIn("not-for-export", repr((nodes, edges)))
        for node in nodes:
            self.assertNotIn("secret", node)
            self.assertEqual(node["status"], "running")
            self.assertNotIn("networks", node)

    def test_standalone_node(self):
        rows = [self._row("my-container", "p1", "")]
        nodes, edges = project(rows)
        standalone = [n for n in nodes if n["id"] == "container:my-container"]
        self.assertEqual(len(standalone), 1)

    def test_edge_structure(self):
        rows = [
            self._row("pod-1", "p1", "svcA", networks=["netX"]),
        ]
        nodes, edges = project(rows)
        self.assertEqual(len(edges), 1)
        for edge in edges:
            self.assertIn("source", edge)
            self.assertIn("target", edge)
            self.assertEqual(edge["kind"], "member")

    def test_network_node_id(self):
        rows = [self._row("pod-1", "p1", "svcA", networks=["alpha"])]
        nodes, _ = project(rows)
        net_nodes = [n for n in nodes if n["id"] == "net:alpha"]
        self.assertEqual(len(net_nodes), 1)


if __name__ == "__main__":
    unittest.main()
