# Periodic semantic review on Fedora

The consumer runs in **dry-run only**. It has no cloud mutation command.
Its only proposed trigger is the existing Workflowy cache sync. The
[example drop-in](../deploy/systemd/workflowy-cache-sync-pkm.conf.example)
is inert and excluded from the runtime deployer's unit list. It runs after a
successful sync. The cache and review have separate success criteria. Check
the review receipt and the post-sync exit codes as well as the service result.
The bridge and the Oracle projection keep their existing roles.

## Input and execution

Use the installed local semantic runtime, the existing owner cache and the
latest complete Desktop backup. A private bindings file maps the keys
`calendar`, `inbox`, `active`, `reference` and `archive` to five verified root
UUIDs. Keep it, the data and the state directory outside Git. Supply the
account time zone. The example uses these same arguments.

```bash
PYTHONPATH=src /usr/bin/python3 -B tools/workflowy_pkm_review.py --prepare-desktop \
  --cache "$CACHE" --desktop-root "$DESKTOP_ROOT" --bindings "$BINDINGS" \
  --state "$STATE" --zone "$ZONE"
tools/workflowy-semantic --review --cache "$CACHE" --desktop-root "$DESKTOP_ROOT" \
  --bindings "$BINDINGS" --state "$STATE" --model "$MODEL" --zone "$ZONE"
```

- A read-only SQLite transaction compares the latest snapshot with all current
  rows. Future or stale snapshots, changed roots, conflicting data or a
  concurrent run stop processing. Use one private state directory per account.
- For a due review, the host preflight checks Desktop JSONL and OPML against
  the committed cache. If they differ, the configured Desktop provider can
  request one new local backup and verify it after readback. This creates
  local files under the configured Downloads backup root. It does not patch
  the tree. The review requires a matched pair even if preflight failed.
- For attachments supply `--evidence "$VERIFIED_PACKAGE"` and
  `--sha256 "$TRUSTED_MANIFEST_SHA"`. An ID, object identity, metadata and byte digest are
  required to reuse a file. New or changed attachments need a verified native
  pull. A local pair makes no independent claim about live capture shortcuts.
- The existing E5 multilingual ONNX encoder processes long content in windows.
  The cache keys include model and input digests. The nearest intent probes
  support routing, and sibling similarity finds candidates. Explicit wording,
  context, links, ownership, dates, attachments and activity determine which
  proposals are allowed. The model never receives credentials or tool access.
- The first eligible sync each local day handles changed and deferred items.
  A new ISO week considers close repeats, explicit backlinks and long-closed
  actions. A new calendar month reviews reference groups. Multiple due periods
  share a single pass. Both direct Calendar days and year/month/day paths
  preserve their original dates. Missed periods coalesce at the next successful input.
  A run without paired metadata cannot advance weekly or monthly review.
- A per-state lock, local before image, reversible journal, readback, rollback
  and final source revision check precede a durable cursor. The cursor and
  private receipt identify the generation, backup and journal. On conflict,
  discard the proposal and use a later committed snapshot. No automatic replay.
  Quarantine lasts at least 30 full days. Expiration also needs confirmation
  and unchanged evidence. The CLI never deletes a live item.

## Evidence and limits

Inspect `last.json`, the named generation's `receipt.json` and
`trial/journal.json` privately. A result of `not_due` means no new review.
A missing receipt, a blocked run or a nonzero command exit is not success.
The recovery command verifies a package against the previously recorded
manifest digest and restores to a fresh, empty **local** destination.

```bash
PYTHONPATH=src python3 -B -m workflowy_importer.pkm_recovery restore "$PACKAGE" \
  --sha256 "$TRUSTED_MANIFEST_SHA" --output "$EMPTY_PRIVATE_DIRECTORY"
```

The [restore criteria](RESTORE_ACCEPTANCE.md) apply separately to a live account.
The local lock cannot serialize other clients. Any later online writer must
share a single mutation path with capture and imports, verify a fresh backup
and ownership, check revisions before each operation and read back each result.
An authoritative applied journal is needed for subsequent ownership decisions.
The trial journal cannot grant that authority. No permanent activation or
production write follows from a successful review. See [current state](PKM_STATE.md).
