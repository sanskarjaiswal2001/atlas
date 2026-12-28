"""Project Atlas handoff example – run with: python -m examples.handoff"""
import json
import tempfile
from pathlib import Path

from atlas_context.graph import Graph, ingest


def main():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "atlas.db")

        # 1. Ingest synthetic Compose: api depends_on db
        ingest(db_path, "compose", "demo", {
            "services": {
                "api": {"depends_on": ["db"]},
                "db": {},
            }
        })

        target = "svc:demo/db"
        before_revision = Graph(db_path).query("impact", target)["revision"]
        ingest(db_path, "facts", "nightly", {"facts": [["job:nightly", "depends_on", "svc:demo/api"]]})
        review = Graph(db_path).query("impact", target, since=before_revision)
        via = {h["id"]: h["via"] for h in review["hits"]}
        path = ["job:nightly"]
        while path[-1] != target:
            path.append(via[path[-1]])
        repeat = Graph(db_path).query("impact", target, since=review["revision"])

        result = {
            "before": before_revision,
            "review": review,
            "path": path,
            "repeat": repeat,
        }
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()