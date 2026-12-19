# Periodic semantic review on Fedora

The semantic consumer creates a dry-run proposal. The separately authorized live
consumer applies the supported reversible operations through the existing REST client.
Its only periodic trigger is the existing Workflowy cache sync. The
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
The installed hybrid post-sync command may return `blocked` with
`NativeUnavailable` while the main sync succeeds. If the next attempt needs
the native app, the scheduled command can return `blocked` with
`DesktopClosed` before reading the dedicated 1Password link. This requires
a previous unavailable connection in the last two hours, no WorkFlowy
singleton marker and no matching process for the user. The private
`desktop-unavailable.json` hint in the live state holds only the time of
the last failed connection. Skipped attempts never extend the wait.

Opening WorkFlowy Desktop and enabling Local MCP allows the next scheduled
review to try the normal connection. An uncertain app check, an expired
hint, an explicit forced review or a manual invocation also uses the normal
path. A successful connection clears the hint. Credential errors and
failures during an operation never start a pause. The review still checks
the local backup first and never marks a blocked period complete.

The recovery command verifies a package against the previously recorded
manifest digest and restores to a fresh, empty **local** destination.

```bash
PYTHONPATH=src python3 -B -m workflowy_importer.pkm_recovery restore "$PACKAGE" \
  --sha256 "$TRUSTED_MANIFEST_SHA" --output "$EMPTY_PRIVATE_DIRECTORY"
```

The [restore criteria](RESTORE_ACCEPTANCE.md) apply separately to a live account.
The [live drop-in example](../deploy/systemd/workflowy-cache-sync-pkm-live.conf.example)
invokes the owner-approved `tools/workflowy_pkm_live.py` from the existing sync.
Use its own private state and bindings. It prepares the current Desktop pair,
pulls and verifies attachments if needed, computes a local proposal, verifies the
complete backup, then acquires the shared Fedora writer lease. The REST client,
capture handler and native rename/benchmark paths share that lease. Other
Workflowy clients cannot be locked by Fedora. The executor checks the current
outline before every mutation and verifies its content, identity, order and
layout afterwards. Server modification timestamps and rank values can change.
Small outlines use the list endpoint and larger outlines use the rate-limited
full export. Live passes cap proposed work at ten items, so a large pass may
still take longer due to the export allowance. One private journal records intent, returned ID and cloud acknowledgement.
Synthetic plan IDs are mapped to actual IDs before ownership is recorded.

Supported operations are category creation, moves, quarantining, edits and mirror
creation. Existing user nodes are never permanently deleted automatically.
A rollback can delete only newly created, verified empty categories or the mirror
created by that transaction. Unconfirmed quarantine remains recoverable after
30 days. Wrong or changed source data blocks the transaction. An unresolved
transaction marker prevents further writes until reconciliation, including where
a cloud response was ambiguous. Do not remove that marker to retry a write.

For a confirmed transaction with the whole outline still matching its
acknowledged state, `tools/workflowy_pkm_live.py --rollback PRIVATE_JOURNAL`
can replay inverses. Stop the review hook before an operator rollback and
reconcile ownership and cursor before resuming. An unresolved intent without
readback requires inspection. Retain all evidence. See [current state](PKM_STATE.md).

## Hybrid weekly and monthly review

The installed post-sync command uses `--hybrid`. Daily routing still runs
through the local E5 encoder. The weekly and monthly decisions come from
the installed, noninteractive, authenticated Codex CLI. A single invocation
can cover both due periods. No eligible changes means no Codex call.
The model sees only the projected current active
outline with opaque identifiers. Attachments, known sensitive or credential
patterns and external-system material are excluded. Rows outside the mutable
scope can supply limited read-only structural context and sanitized short titles
without actionable identifiers, with URLs removed. Recently modified rows,
nested calendar conversations and long rows remain protected from changes.
Eligible text and sanitized context are processed by the authenticated
ChatGPT/Codex service.
It is never placed in Git.

The CLI receives a JSON schema, runs with the read-only sandbox, shell and
hooks, apps, plugins and memories disabled, no user-configured MCPs and no
subagents. The ephemeral turn
returns candidate operations, not a workflow mutation. The host checks
successful completion and the absence of tool calls. The local planner
rejects stale input, invented targets, unsafe sources, quantities that differ,
unowned categories and operations outside the requested period. Weekly
duplicates are moved to quarantine, relations are appended as links, long
closed work can be archived and suitable dated entries can acquire mirrors.
Monthly decisions may create a coherent category, merge owned categories
with all children accounted for, or quarantine an empty old owned category.
The existing reversible writer handles all accepted operations.

If Codex is unavailable, daily routing can still run and the weekly/monthly
clocks remain due. A later sync retries Codex. The one-time owner-requested
`force-review.json` marker in the private live state normally requests all three
periods. A focused secondary review is the exception described below.
The marker is consumed only after a successful applied receipt. Work deferred
by the write budget leaves its period due. No new scheduler or service is required. The exact model output and per-call
receipt stay in private state outside Git. Large requests are split into
bounded chunks, so cross-chunk relationships may be missed. The model
does not receive content excluded by the local privacy and context guards.

### Reusing confirmed decisions

The private ownership ledger stores one fingerprint per node and review type.
Weekly relationships and monthly categorization have independent coverage.
The planner checks which items reached the advisor. After cloud verification,
it records the resulting content, completion, location, non-backlink views,
applicable category membership and owner exclusions as digests. A decision to
leave an item unchanged counts. A failed turn or deferred operation does not.
Earlier proposals without coverage data cannot populate the ledger automatically.

The passage of another week or month, incidental timestamps, sibling order
and incoming automatic backlinks do not reopen classification. Changed inputs,
the existing age thresholds or an explicit focused request can reopen it.
A previously reviewed item can appear as a comparison for a new relation or
as a category destination. Its empty review list prevents a standalone action.
Neither read-only context nor comparison targets can trigger an advisor call
on their own. Deletes from the outline are pruned on the next ledger update.

### Automatic backlink views

Workflowy can expose automatic backlinks as mirror rows beneath an empty
container under the linked item. The planner matches all members of such
a container to forward links in their original rows. A match permits
semantic routing of the canonical source and a new managed view, while
preserving every existing backlink. An unknown or ordinary user mirror
continues to block creation of another view unless the existing managed
view can be relocated safely. Backlink and link-bearing rows presented to
Codex are route-only, use sanitized display text with URLs removed, and
remain excluded from semantic deletion, merging or rewriting. This
recognition is structural rather than a provider-supplied backlink flag,
so only reversible routing may use the inferred classification.

### Organizing linked topics

The monthly Codex review can organize linked topics left in the loose
Notes root. A topic is eligible when it is a canonical direct child with
no own note or user-authored descendants, and its subtree consists of
empty rows and verified automatic backlink containers. The model may
assign even a single such topic to a coherent managed category in
Riferimenti. The planner verifies and moves the existing topic branch,
rather than recreating its identifier, and preserves every backlink,
forward-link target and child. Genuine content or attachment-bearing
branches remain protected. Reuse an existing managed category with a
matching title. A moved topic leaves the loose Notes root and is no longer
eligible for repeated relocation under this rule.

### Secondary semantic categories

During each monthly review, Codex considers the primary category and existing
secondary paths of new or changed eligible subjects. There is no per-subject quota.
Each additional placement must provide a distinct practical way to find the
subject. A category must still describe that subject if the other notes
mentioning it are removed. A transaction or conversation belongs to the event
note. Internal links and backlinks already express its relationship to the
subject. Focused reviews omit read-only context. Monthly read-only context
omits notes linking to eligible subjects and linked topics. Weekly routing
can still evaluate the event itself.

The private ownership ledger can record a corrected placement under
`excluded_secondary` as a subject ID mapped to rejected category IDs.
The planner checks the resolved destination, including category reuse by
label. The exclusion applies only to this pair and leaves manual views alone.
No additions are needed when the current paths suffice. Codex should
reuse categories and avoid synonyms, overlapping labels and speculative uses.
The planner rejects duplicate destinations and the primary location. Each
accepted placement is a native mirror. Existing views, links, children and
the primary location remain intact. The normal batch budget still applies.
Work beyond the budget leaves the period due for another review.
The planner limits this to canonical reference leaves or linked topic branches
with verified backlink-only descendants; arbitrary content subtrees and
attachments are not mirrored by this rule. Generic security category names
such as password management are allowed as category labels without allowing
credential-bearing input. A private force marker with a nonempty
`secondary_hints` map selects a focused review. Map each subject UUID to an
empty list for an independent decision, or supply safe labels only when
explicitly requested. The model sees opaque IDs. Its short assessment and
the prompt digest are kept in the private call receipt, even for zero proposals.
Only secondary placements of the requested subjects are allowed in this run.
It bypasses their quiet interval and leaves normal maintenance clocks intact.
Revision checks, write journal, rollback and the existing timer still apply.
