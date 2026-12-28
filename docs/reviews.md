# Review a dependency change across sessions

From a trusted Project Atlas checkout with Python 3.10 or newer, run:

```sh
python -m examples.handoff
```

The example builds a temporary SQLite graph, checks a database, adds a nightly job and starts a fresh review using the saved revision. Look for `job:nightly` via `svc:demo/api` in the change and an unchanged repeat. No Docker daemon, model or prior chat is required.

## Read-only change review

Use an installed `atlas` from the trusted version, not code from a pull request. Have a trusted importer prepare a separate database containing the baseline and proposed declarations in the same history. Treat proposed files as data only. Run from the trusted checkout with read-only access, no write token or deployment credentials. Set `DB` to that database and `REV` to the last verified revision for this target and depth.

```bash
set -o pipefail
atlas --db "${DB:?}" impact svc:demo/db --since "${REV:?}" | python -m examples.check_review
```

Inspect the JSON and exit status: **0** means unchanged within the recorded scope, **1** means changes need review, **2** means unknown or invalid input. Treat command failures or missing output as unknown. None authorises a merge or restart. Missing declarations can hide dependencies.

## Scheduled report

Run the same check after each successful trusted refresh, using a persistent database rather than a rebuilt one. Capture stdout and exit status together. Notify the operator on changes or unknown results; retain the old checkpoint on failure, stale evidence or incomplete coverage. After verifying the result against current sources, save the reviewed revision alongside the database identity, target, direction and depth. If the history or query scope changes, establish a new baseline rather than comparing unrelated revisions.
