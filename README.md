<p align="center"><img src="docs/project-atlas.svg" width="100%" alt="Project Atlas — a local ontology for services, AI agents and scheduled jobs"></p>

<h1 align="center">Project Atlas</h1>
<p align="center"><strong>Before you restart a database, see which agents and jobs depend on it.</strong></p>

[Try a fresh-agent handoff and automate change reviews](docs/reviews.md).

Project Atlas turns Docker Compose services, AI tools and scheduled jobs into a local dependency graph. Explore it in a dashboard, query it as JSON or give an agent read-only access over MCP. The graph lives in SQLite.

**Index** · [Example](#one-database-two-paths-to-check) · [Ontology](#ontology) · [Comparison](#how-it-compares) · [Agent benchmark](#agent-benchmark) · [Quickstart](#quickstart) · [Reference](#reference) · [Dashboard](#dashboard)

## One database, two paths to check

You're about to restart `db`. The API uses it, but so does a background worker. Follow those links backwards and you find two more things to check after the restart: a planner's search tool and a daily job.

![The planner reaches db through search and api. The daily job reaches db through worker.](docs/paths.svg)

*Selected paths from the [Compose](examples/compose.json) and [agent](examples/agents.json) examples. Arrows point towards dependencies.*

| Question | How Project Atlas helps |
| :--- | :--- |
| What should I test after a change? | Use `impact` to find direct and indirect dependants. |
| What does this agent need? | Use `deps` with a depth limit to isolate the next hop instead of reading the entire stack. |
| Can I trust this result? | Check the source and freshness of the snapshot. A missing link may mean missing data. |

The graph describes **declared relationships**, not observed traffic. Sharing a Docker network alone doesn't make one service depend on another.

## Ontology

An **ontology** is the vocabulary behind the map. It defines what each object is and what a link between two objects means. That distinction changes the answer to a practical question: *who needs to know about database maintenance?*

- `worker` **depends on** `db`. Follow that link backwards to find the worker and, one step further, its scheduled job.
- `worker` **belongs to** a network. Use that link to explore neighbours. Sharing the network alone never puts another service on the impact list.

[Palantir Foundry’s Ontology](https://www.palantir.com/docs/foundry/ontology/overview/) is a useful reference for the idea of modelling real systems as objects, properties and links. Project Atlas is independent and deliberately narrower: it lets you inspect relationships locally, without an action layer that changes the systems being mapped. No Palantir account or integration is involved.

## How it compares

| Start with… | When you need to… | What Project Atlas adds |
| --- | --- | --- |
| [Docker Compose](https://docs.docker.com/compose/how-tos/startup-order/) | Control startup order within a stack. | Trace a dependency beyond the Compose file to a job or agent once you declare the connecting links. |
| [Backstage Software Catalog](https://backstage.io/docs/features/software-catalog/) | Track software ownership and metadata across teams. | Run a local impact check from the CLI without setting up a developer portal. |
| [Graphiti](https://github.com/getzep/graphiti) | Build a knowledge graph that tracks facts over time. | Trace explicit dependencies without an LLM, embeddings or a separate graph database. |

**Choose Project Atlas for a pre-change check.** If you need to know whether a service is receiving traffic right now, check your telemetry. A missing link means the graph has no recorded dependency, not that a restart is safe.

## Agent benchmark

### Time to the same answer

**Seven hops: 7.54 seconds with Atlas vs 25.07 seconds with one-hop tools and a skill.** Both found the same affected jobs and checked every status. Atlas returns the downstream jobs in one call instead of making the agent follow each link.

![Median seconds to a verified answer at one, three and seven hops](evals/workflows/timing.svg)

Across 12 matched reviews, Atlas took **100.0 seconds** in total versus **182.8 seconds** for one-hop tools (45% less time). One-hop tools were fastest for a single hop. A custom recursive tool was fastest overall at **93.4 seconds**. Atlas gives agents that traversal without writing a custom tool for each graph.

All 36 reviews passed. We used GPT-6.3-Astra with low reasoning effort, three synthetic workflows of four reviews each, rotating tool order and retaining history within each workflow. Each depth has four observations per setup. Wall time includes model calls, tool execution, retries and Atlas graph setup. The fourth review injects a transient status failure.

[Traces](evals/workflows/timing.jsonl) · [Runner](evals/workflows/timing.py) (choose a fresh output path to rerun) · [Report and chart](evals/workflows/timing_report.py)

### Long-running reviews

**Atlas completed 108/108 change reviews with 55.2% fewer tool calls and 73.5% fewer prompt tokens** than batched one-hop lookups. All three setups passed every review. Atlas matched a hand-written recursive tool without requiring the agent developer to implement the traversal.

![Prompt tokens across 108 reviews: one-hop 875,745, custom recursive 232,423, Atlas 232,423](evals/workflows/rolling.svg)

<details>
<summary>How we tested unattended runs</summary>

A local model (huihui-qwen4-35b) reviewed 12 successive changes per run across nine synthetic fixtures. Each setup used a skill. We rotated setup order, cleared conversation history halfway through and injected a retryable status error twice per run. A pass required the exact set of enabled, affected jobs and fresh dependency and status evidence.

| Setup | Tool attempts | Prompt tokens | Of which uncached |
| --- | ---: | ---: | ---: |
| Batched one-hop | 525 | 875,745 | 29,350 |
| Custom recursive | 235 | 232,423 | 14,067 |
| Atlas | 235 | 232,423 | 13,047 |

Prompt totals include repeated history and cached tokens. They measure context processed across requests, not billing savings.

[Runner](evals/workflows/longrun.py) · [324 review traces](evals/workflows/rolling.jsonl) · [Offline replay and chart](evals/workflows/rolling_report.py)

</details>

### Single reviews

What happens when a service change affects jobs seven hops away? In six paired synthetic reviews, a local model (`huihui-qwen4-35b`) used **9 → 2 median tool calls** and **4,605 → 889 median cumulative prompt tokens** with Atlas added to the same tools and skill. Strict passes were **1/6 → 2/6** at that depth. Across all depths, **3/18 → 4/18**.

**Across 100 simulated handoffs**, Atlas recovered the exact affected jobs from both the current and previous revision every time. A seven-hop lookup took one Atlas query instead of seven batched one-hop lookups. A custom recursive helper also got the current answer in one call. [Scripted comparison and receipts](evals/workflows/README.md#revision-replay)

![Strict passes, median tool calls and prompt tokens at one, three and seven hops](evals/workflows/results.svg)

For long-running agents, keep the dependency map outside the conversation. After a handoff, the next worker can query `impact` and check the affected jobs live instead of rediscovering each link. Validate the final command before execution: this test measured dependency depth, not unattended uptime.

[Method and failure cases](evals/workflows/) · [36 trial traces](evals/workflows/trials.jsonl) · [Reproduce the report](evals/workflows/report.py)

## Quickstart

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

## Resume a paused run

Save the top-level `revision` from `impact` or `deps`. When the agent resumes, check what changed before acting on its old plan:

```sh
atlas --db demo.sqlite impact svc:demo/db --since 1
```

Use the same database, target, direction and depth. MCP accepts `since` too. A complete `delta` lists added and removed hits, plus before/after records for hits whose immediate predecessor, hop count or supporting sources changed. It compares one shortest explanation per ID, not every edge. If either traversal was cut short or the target was unknown, Atlas returns `complete: false` with reasons instead of guessing. Check current freshness separately: unchanged paths don't guarantee live services.

## Reference

**Scope:** dependency queries use declarations, not traffic. Neither network membership nor a dependency guarantees an outage. Compose conditions and optionality are not modelled. Verify timestamps, coverage and live state before acting.

<details>
<summary><strong>Import Docker Compose services</strong></summary>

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

</details>

<details>
<summary><strong>Configure MCP</strong></summary>

For a JSON client config with a top-level `mcpServers` object, project the registered server aliases explicitly:

```sh
atlas discover-mcp support examples/mcp.json
atlas discover-mcp support examples/mcp.json | atlas facts support-mcp
atlas deps agent:support --depth 1
```

`discover-mcp HARNESS FILE` reads only the file you name (or stdin if you pass `-`); it never scans home directories, starts servers, makes requests or opens the Atlas database. It emits a facts snapshot of `agent:HARNESS → mcp:HARNESS/ALIAS` declarations. Use a distinct harness ID for each client or profile: the same alias in two clients need not point to the same server. This is an inventory of aliases, not a list of available MCP tools or a claim that a server is running. Link an alias to a shared tool or service separately if you know the dependency.

The input must be UTF-8 JSON up to 1 MiB, with unique object keys and an object per server. `"disabled": true` entries are omitted; non-boolean flags are rejected. Other server values, including commands, arguments, URLs, headers and environment, are not copied into the facts. An empty object emits `{"facts":[]}`. Only pipe a successful snapshot into ingest; if your shell supports `pipefail`, enable it in automation so an upstream failure is visible. Treat alias names and the resulting facts as local inventory; never put secrets in names. YAML, TOML and client-specific formats with a different layout are not read by this command.

</details>

<details>
<summary><strong>Object IDs and revisions</strong></summary>

- IDs are case-sensitive `type:identifier`. Use `svc:project/service` for Compose. A link points from consumer to dependency. Only `depends_on` is supported. References count as known even without a service declaration.
- Refresh by repeating the import. Each source replaces only its own claims in a SQLite transaction. An unchanged snapshot updates its check time without creating a revision. `{"facts":[]}` clears a facts source from the current view. Old snapshots remain on disk.
- `atlas sources` reports latest revisions and UTC check times. `atlas impact svc:shop/api --at 1` reconstructs the graph after global revision 1. Check times reflect the last validation of that version, not historical event times.
- The graph is reconstructed in memory per query for small inventories. Breadth-first traversal visits each ID once. Default depth 4, maximum 12. `depth_limited` means another hop exists; `truncated` means the 100-result cap was reached with more matches. Search also caps at 100.

</details>

<details>
<summary><strong>Connect two agent harnesses</strong></summary>

These synthetic configs both declare `catalog`, one over HTTP and the other over stdio. Atlas keeps the aliases separate. Only the explicit `mcp-links` facts say that both depend on the same API; the importer cannot infer that connection and runs neither server.

```sh
atlas --db mcp-demo.sqlite compose demo examples/compose.json
atlas discover-mcp planner examples/mcp.json | atlas --db mcp-demo.sqlite facts planner-mcp
atlas discover-mcp reviewer examples/mcp-reviewer.json | atlas --db mcp-demo.sqlite facts reviewer-mcp
atlas --db mcp-demo.sqlite facts mcp-links examples/mcp-links.json
atlas --db mcp-demo.sqlite impact svc:demo/api --depth 2
```

The first hop returns `mcp:planner/catalog` and `mcp:reviewer/catalog`. The second hop returns `agent:planner` and `agent:reviewer`. Each step names its evidence; `mcp:reviewer/notes` is not affected by any declared link to this API.

</details>

<details>
<summary><strong>Check freshness</strong></summary>

Latest `impact`, `deps` and `search` results include a `freshness` object over CLI and MCP:

- `stale_source_count` and `unknown_age_source_count` cover all current snapshots, even on empty results or unknown targets. A source is stale when last checked more than 24 hours ago (`max_age_seconds: 86400`). Missing, invalid or future timestamps have unknown age.
- In `impact` and `deps`, `stale_evidence` and `unknown_age_evidence` name only sources already cited for returned edges. A source is still flagged if another source supports the same edge. `search` reports counts only. Use `atlas sources` for the full list of check times.
- `--at` returns `freshness: null`: revisions preserve graph contents, not the record of when each version was checked. No freshness assessment is made for historical views.

These warnings do not hide results or measure runtime health. Refresh the relevant snapshots before relying on the map. Zero counts do not prove inventory completeness or make an empty impact result permission to act.

</details>

<details>
<summary><strong>Connect an agent</strong></summary>

Install `python -m pip install '.[mcp]'` from the checkout. Add this entry to a trusted stdio client, substituting absolute paths:

```json
{"mcpServers":{"atlas":{"command":"/absolute/path/to/atlas","args":["--db","/absolute/path/to/demo.sqlite","serve"]}}}
```

The database must exist. `search`, `impact` and `deps` use SQLite read-only mode. Clients cannot choose files, write data, run SQL or restart services through these tools. Any client granted access can enumerate inventory; use separate databases for separate trust boundaries. A remote model may see tool results.

**Suggested agent instruction:** Resolve IDs with search. Check impact before changes, use depth 1 only for direct questions, and cite evidence, limits and freshness warnings. Unknown, stale or empty results are never permission to proceed.

</details>

<details>
<summary><strong>Verify the graph</strong></summary>

```sh
python -m unittest discover -s tests -v
# Optional: local OpenAI-compatible endpoint, synthetic prompts only
python -m evals.routing --port 8080 --model my-local-model --suite all
```

The stdio integration test needs the MCP extra. CI also invokes the installed `atlas` executable from outside the checkout: the core install must produce exact JSON results without the MCP SDK, and the MCP install must serve the same results over real stdio, including after a refresh. To repeat the installed checks in a fresh virtual environment, run `python -I tests/installed_smoke.py core` after installing `.` and `python -I tests/installed_smoke.py mcp` after installing `.[mcp]`.

Run the optional evaluator from the checkout; Atlas itself does not call a model. `smoke` runs the eight original questions, `fixed` runs 40 frozen paraphrases of those questions, and `heldout` tests a separate synthetic inventory with shared aliases, isolated services and explicit hop limits. The score checks the exact direction, ID and depth (or explicit abstention), then the exact returned IDs and traversal limits in the actual graph. A malformed model response fails the case; it is not counted as abstention.

The evaluator looks for one literal ID, qualified name or unique alias before sending a request to loopback. Unknown or colliding aliases and invalid literal hop limits abstain locally; direction and phrasing such as “immediately” still depend on the model. It may also abstain on a question that mentions a second entity only as context. These are synthetic routing checks, not a general accuracy or safety estimate.

</details>

## Dashboard

<details>
<summary><strong>Run the private Docker dashboard</strong></summary>

Install `pip install '.[live,mcp]'`. Keep a private `~/.local/state/atlas/projects.json` outside the checkout mapping trusted Compose project names to ordered paths, e.g. `{"demo":["/srv/demo/compose.yaml"]}`. Use `{}` for runtime membership only. Protect the directory with mode 0700. Run from the checkout:

```sh
umask 077
python -c 'from atlas_context.snapshot import sync; sync()'
python -c 'from atlas_context.web import run; run()'
```

Open `http://127.0.0.1:8097/`. No built-in authentication: keep it private. Schedule only the first command every minute on a trusted Docker host. For optional Hermes discovery, pass `hermes=Path.home()/'.hermes'` to `sync` after importing `Path` from `pathlib`. This adds profile IDs, enabled MCP server names and scheduled agent job IDs, not prompts, credentials or commands. These links describe configuration, not observed usage. Connect an MCP client to `atlas --db /absolute/path/to/context.sqlite serve` using the state directory above for search, impact, deps and topology.

The collector groups running replicas by project/service, unions their network memberships and reports the worst sampled status. Configured-only services in active projects are not necessarily running. Only attached networks are shown. Simple YAML `depends_on` declarations are combined across approved files; this is not the full Compose renderer. Includes, extends and unsupported tags may yield warnings and missing edges. Check `topology` warnings and `updated` before trusting negative results. A failed collection can leave the previous snapshot visible. Only dependency edges go into traversal; network membership and status live in the current JSON view.

</details>

## License

Project Atlas is source-available under the [Sustainable Use License 1.0](LICENSE).
You can use and modify Atlas for your own internal business purposes or for
personal or non-commercial use. You may share copies or forks only free of
charge for non-commercial purposes. Keep the notices, include the license
and clearly identify changes. Selling Atlas or charging for hosted access
requires separate permission from Sanskar Jaiswal.
