# Does Atlas help an agent finish a change review?

**The clearest win was less work, not proven reliability.** On seven-hop chains, a local model (`huihui-qwen4-35b`) used 889 rather than 4,605 median cumulative prompt tokens (80.7% fewer). Strict completions went from one to two out of six. That is not enough to establish a success-rate improvement.

![Calls and token use by dependency depth](results.svg)

## The experiment

Before changing a service, identify the affected jobs and check live status. Both arms get the same procedural skill, a reverse lookup and a status tool. The baseline can request multiple IDs at once. The other arm also gets an Atlas impact command backed by the actual graph query, returning compact IDs. Atlas does not replace live checks. See [the exact prompt, fixture and grader](run.py).

The model (temperature 0, thinking off) chose commands over up to 11 turns. Six seeds per depth, paired on the same synthetic facts, alternating which arm ran first. The two branches have four real jobs and two decoys. A strict pass requires the expected answer and the required status checks. Failures stay in the cost figures. Prompt counts sum reported input across turns, including repeated history; they are not unique context size or a bill.

| Hops | Skill + tools | Strict | Relaxed¹ | Calls | Prompt tokens | Generated | Seconds | Index ms |
|---:|:---|---:|---:|---:|---:|---:|---:|---:|
| 1 | baseline | 2/6 | 6/6 | 3 | 1,129 | 74.5 | 5.296 | 0 |
| 1 | + Atlas | 0/6 | 6/6 | 2 | 721 | 45.5 | 2.974 | 5.066 |
| 3 | baseline | 0/6 | 4/6 | 5 | 2,020 | 105.5 | 4.401 | 0 |
| 3 | + Atlas | 2/6 | 5/6 | 2 | 777 | 45.5 | 2.121 | 4.898 |
| 7 | baseline | 1/6 | 2/6 | 9 | 4,605 | 172.5 | 8.275 | 0 |
| 7 | + Atlas | 2/6 | 4/6 | 2 | 889 | 47 | 1.943 | 5.542 |

All cost columns are medians. Index setup is reported separately; timings are local and sensitive to caching and load. The model chose impact in 18/18 Atlas runs.

¹ **Post hoc diagnostic, not the primary score.** The model often included a literal `JOB` in the final command. Ignoring only that extra marker takes the totals from **3/18 vs 4/18** to **12/18 vs 15/18**. A strict downstream parser would still reject those commands. Compare seed 20 at one hop with seed 25 at seven hops: a formatting miss and a baseline run that exhausted the turn budget are different failures.

## Inspect or reproduce

From the repository root:

```sh
python evals/workflows/report.py
```

[All 36 trial records](trials.jsonl) include expected answers, model commands, tool observations, checks and per-turn usage. [Report source](report.py) includes a deterministic traversal control. To rerun inference, check the endpoint and model in `run.py` first, then redirect its stdout to a **new** JSONL file. Do not overwrite the reference run. Model output and latency can vary.

## Where this stops

A scripted traversal can solve this too. The benefit measured here is giving the model a ready-made traversal rather than asking it to manage the frontier. This does not establish superiority over a custom script or another graph engine. The skill is shared prompt text, not a full Hermes session. One model, repeated graph shapes and a fixed turn cap limit generalisation; deeper chains put more pressure on that cap. No production uptime, stale collector, multi-hour memory or real change execution was tested. For shallow checks, the ordinary tools were sufficient and scored better under strict parsing.

## Revision replay

A scheduled check starts with a fresh graph reader after each update. Which jobs depend on the database now, and which did before the update?

| Current impact method | Calls per update | Exact job sets |
|---|---:|---:|
| Batched reverse lookup | 7 | 100/100 |
| Custom recursive helper | 1 | 100/100 |
| Atlas impact | 1 | 100/100 |

After one initial import, each of 100 updates rotates five of twenty synthetic chains onto the database. Each chain has six tools and one job. The generator defines the expected jobs independently of traversal. All three methods see the same 140 declarations. A second Atlas query opens the prior revision and matched the saved prior job set 100/100 times. A script could retain its own history too.

Counts describe the lookup interface, not runtime or internal operations. They exclude ingestion, opening the graph, historical reads and status filtering. Enabled jobs are shown for context only. These are repeated deterministic checks on a periodic fixture, not independent agent trials or evidence of model accuracy. No model or GPU is involved.

[Source](revisions.py) · [Per-update results](revisions.jsonl)

```sh
python -m evals.workflows.revisions > /tmp/replay.jsonl
diff evals/workflows/revisions.jsonl /tmp/replay.jsonl
```
