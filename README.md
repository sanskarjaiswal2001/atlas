# Atlas

**If I restart this database, which agents and jobs might notice?**

Atlas gives multiple agent harnesses the same local dependency map. It joins Docker Compose declarations with links you supply for tools, agents and jobs. Ask from a terminal or over read-only MCP. No model, Docker socket, vector store or background service required for queries.

```text
agent:planner → tool:search → svc:demo/api    → svc:demo/db
                                         ↘ svc:demo/cache
job:daily ────────────────→ svc:demo/worker → svc:demo/db
```

## Try it on a synthetic stack

Python 3.10+. Run from the checkout in your Python environment:

```sh
git clone https://github.com/sanskarjaiswal2001/atlas.git
cd atlas
python -m pip install .
atlas --db demo.sqlite compose demo examples/compose.json
atlas --db demo.sqlite facts agents examples/agents.json
atlas --db demo.sqlite impact svc:demo/db
atlas --db demo.sqlite deps agent:planner --depth 1
atlas --db demo.sqlite sources
```

The first query returns **API and worker** at one hop, **search and daily** at two, then **planner** at three. Follow `via` back to the target for one shortest explanation. Each step names the sources that support that edge. The second query returns only `tool:search`.

## Map your own stack

From a trusted Compose directory, choose a unique, stable project key:

```sh
docker compose config --format json | atlas compose shop
atlas search shop
atlas deps svc:shop/api
```

Pipe directly: rendered Compose can contain secrets. Atlas persists only service names and `depends_on` links, not environment, images or raw configuration. The default database is `~/.atlas/context.sqlite`. Protect it like your inventory. Do not put secrets in IDs.

Bridge other harnesses with a JSON snapshot, not a plugin:

```sh
printf '%s' '{"facts":[["agent:support","depends_on","svc:shop/api"]]}' | atlas facts support
atlas impact svc:shop/api
```

- IDs are case-sensitive `type:identifier`. Use `svc:project/service` for Compose. A link points from consumer to dependency. Only `depends_on` is supported. References count as known even without a service declaration.
- Refresh by repeating the import. Each source replaces only its own claims in a SQLite transaction. An unchanged snapshot updates its check time without creating a revision. `{"facts":[]}` clears a facts source from the current view. Old snapshots remain on disk.
- `atlas sources` reports latest revisions and UTC check times. `atlas impact svc:shop/api --at 1` reconstructs the graph after global revision 1. Check times reflect the last validation of that version, not historical event times.
- The graph is reconstructed in memory per query for small inventories. Breadth-first traversal visits each ID once. Default depth 4, maximum 12. `depth_limited` means another hop exists; `truncated` means the 100-result cap was reached with more matches. Search also caps at 100.

## Connect an agent

Install `python -m pip install '.[mcp]'` from the checkout. Add this entry to a trusted stdio client, substituting absolute paths:

```json
{"mcpServers":{"atlas":{"command":"/absolute/path/to/atlas","args":["--db","/absolute/path/to/demo.sqlite","serve"]}}}
```

The database must exist. `search`, `impact` and `deps` use SQLite read-only mode. Clients cannot choose files, write data, run SQL or restart services through these tools. Any client granted access can enumerate inventory; use separate databases for separate trust boundaries. A remote model may see tool results.

**Suggested agent instruction:** Resolve IDs with search. Check impact before changes, use depth 1 only for direct questions, cite evidence and mention limits. Unknown, stale or empty results are never permission to proceed.

## Verification

```sh
python -m unittest discover -s tests -v
# Optional: local OpenAI-compatible endpoint, synthetic prompts only
python -m evals.routing --port 8080 --model my-local-model
```

The stdio integration test needs the MCP extra. The evaluation asks a model to select direction, ID and depth or abstain. It checks the selection and the IDs returned by the real graph. It does not evaluate free-form answers or autonomous remediation. With `huihui-qwen4-35b`, consecutive runs scored 7/8 and 8/8. The miss was direct versus transitive scope on an isolated service, not a different set of affected entities. This is a smoke test, not a general accuracy estimate.

**Scope:** declared links only. Atlas does not observe traffic, infer undeclared dependencies, track runtime health or guarantee an outage. Compose conditions and optionality are not modelled. Failed refreshes leave previous data in place. Inspect timestamps and confirm live state independently.
