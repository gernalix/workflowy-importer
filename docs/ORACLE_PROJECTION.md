# Oracle projection: SQLite for Datasette and Calendar day feed

## Backup and restore

[Workflowy Pro's daily Dropbox backup](https://workflowy.com/help/upgrades-billing)
is for restoring account content; [restoring from Dropbox](https://community.workflowy.com/t/account/1698)
adds a restored copy rather than overwriting the current outline. Verify the
backup is enabled and current for the owner before relying on it; test restore
only in a separately authorized operation. The [desktop automatic local export](https://blog.workflowy.com/product-update-2026-9-pdfs-in-panes-export-more/)
saves the outline as OPML and JSONL but does not include uploaded files.

Neither route populates the SQLite projection, publishes the Calendar-day feed
or replaces Fedora's Markdown importer, bridge, cache, capture and routing. Keep
one owner for each output. Do not enable a second recurring raw backup merely
because both components now share a source repository. On 2026-12-03 UTC the
Fedora backup timer was disabled; the Oracle import timer was enabled and its
last observed run succeeded. That is a historical observation, not current
health and not proof of Dropbox recoverability.

The native desktop backup in `~/Downloads/Workflowy Backup` is separate
from the Fedora toolkit backup timer. A disabled toolkit timer does not
mean native outline exports stopped. For a parse-only rehearsal, select
`backup.opml` and `stream.jsonl` from the same native backup directory.
Check hierarchy and order within that pair; equal line or node counts
do not establish parity. Oracle's raw JSON is an independently timed
snapshot: record both capture times before comparing suppliers, and do
not treat intervening edits as format loss. Nonempty files are an output
receipt, not evidence that the files parse or restore. Neither path
verifies attachment bytes; use [Restore acceptance](RESTORE_ACCEPTANCE.md).

Before a separately approved restructure, pin the pre-change outline with
**Settings → Local Backup → Backup Now**. Since the
[November 2026 release](https://community.workflowy.com/t/4-3-2611021619-nov-05-2026/1845),
Workflowy retains the configured number of automatic copies and does not
rotate manual copies. Verify the fresh OPML/JSONL pair on an independently
readable destination. A pinned outline is not an attachment backup.

## Inputs and outputs

`components/oracle_projection/` contains the separate Oracle job and private
output contracts:

- **Input:** a single authenticated read from the existing Workflowy beta
  list-all endpoint; Oracle supplies its credentials and runtime dependencies.
  The original runtime adapter fetches with `requests` and uses the existing
  `telegram_notify.py` adapter. Neither is needed for offline projection tests.
- **Source lineage:** the job writes a timestamped JSON and a latest JSON.
  Node rows carry `source_json` referring to the timestamped artifact. These
  files are ingest evidence and recovery inputs, not merely a second copy for
  disaster recovery. Preserve them until an equivalent lineage is proven.
- **SQLite and feed:** upsert `workflowy_nodes`, record `workflowy_import_runs`,
  and replace `workflowy_days` transactionally with node updates. Write the
  Calendar-day feed atomically after the SQLite commit. Only exact day nodes
  under the Calendar/year/month hierarchy qualify. Distinct nodes for the same
  date remain distinct. A later feed failure can leave committed SQLite data;
  do not infer database rollback or retry a separate live writer to compensate.

Source provenance: `gernalix/workflowy-import` commit
`e3484dcd525a1b9b8e16411fdfa68246afaa5894`. Its four runtime modules
(`workflowy_job.py`, `workflowy_days.py`, `workflowy_storage.py`,
`workflowy_failure.py`) and three original offline tests were copied
byte-for-byte. The component adds synthetic successful/failed job tests. No
Fedora client, cache schema, deployed unit, runtime target or data was migrated.
Keep the API contract unchanged until a separate equivalence check verifies
payload shape, identifiers, parent links, mirror semantics and Calendar days.

## Diagnosis without live writes

Check the existing Oracle `workflowy-import.timer` and most recent service
result, then compare the latest SQLite import receipt, the age of its referenced
JSON and the age of the generated day feed. Report only status, timestamps and
counts, never the outline or credentials. A present file or an enabled timer
does not by itself establish a successful import. For reproduction, use the
synthetic suite; do not make a new authenticated request or write to the real
database/feed. Other Workflowy commands and the Fedora deploy script are not
diagnostic entrypoints for this component.

## Offline validation

From the repository root:

```bash
python3 -I -S -B -m unittest discover -s components/oracle_projection -v
PYTHONPATH=src python3 -B -m unittest discover -s tests -p test_oracle_projection.py -v
```

All payloads, database paths, backup snapshots and notifications are synthetic.
The standalone suite uses only standard-library Python. The normal Fedora suite
also calls the isolated suite so integration does not silently drop it.
Do **not** run the Oracle entrypoint as a smoke test: it fetches account data,
writes backups, SQLite and the feed, and may notify.

## Cutover and rollback

Local source changes do not activate any service. Existing Oracle entrypoint is
the deployed `workflowy_job.py` in the registered `/opt/workflowy_import`
runtime behind `workflowy-import.service` and its timer. Do not use the Fedora
`deploy_runtime.py` to install this component (it updates Fedora units and
restarts the capture bridge). Before any separately authorized cutover:

1. Record the deployed script hashes, unit binding and private output paths.
   Keep the existing Oracle source and a verified consistent backup of SQLite,
   JSON and the feed.
2. Stage the four sibling scripts together, preserving the existing entrypoint,
   environment contract, dependencies and one scheduled writer. Confirm synthetic
   parity before introducing new source material or changing a consumer.
3. For an authorized trial, compare import status, node/day counts, feed freshness
   and consumer visibility. If acceptance fails, restore the previous script set
   and binding. Recover SQLite/feed only through the Oracle owner's verified
   backup procedure; don't restore over later good data blindly.
4. Only after runtime acceptance consider marking the old source repository
   inactive. Do not delete it or remove a backup source before a restore test.
