# Private outline recovery and semantic maintenance

Owner: Codex on Fedora. Task `workflowy-pkm-20261218`, base
`376c6c4a2a8785cbee02f266e1ab570c1b3129ea`. Exclusive source scope:
PKM recovery, local analysis, maintenance proposals, their tests and docs,
and safe handling of ambiguous moves in the Workflowy client. Existing Oracle
projection, bridge, cache, schedulers and other consumers retain their owners.

## Checkpoint

- Confirmed the upstream protocol at `b14179b90a0f65c0a0fa2c8e1ea90a78854182cf`.
  Read the project entry, backup, restore acceptance and automation contracts.
  Existing local MCP and REST routes can read the same outline. Use the
  historical edit benchmark only for comparable operations.
- A manual Desktop export and separate authenticated read of the official
  API are held privately. Neither the snapshots, identifiers, private
  paths, plans, model output nor their content hashes belong in Git.
- The initial read-only gate was respected. After review, the owner explicitly
  confirmed a full reset while retaining the verified recovery package. This
  does not authorize ongoing writes by a scheduled process or emptying trash.

- The manual native pair matched the independent copy. Two cloud exports
  agreed. The offline rehearsal reconstructed the full current snapshot in a
  separate SQLite database and verified ordered siblings, mirror origins,
  known link targets and attachment bytes on readback. The original, previous
  evidence and repaired derivatives are kept separate. Missing origins, broken
  links and previously deleted files prevent an exact live recreation claim.
- The local encoder covered the current outline without network access.
  Reprocessing identical input encoded zero new windows. Similarity alone
  cannot establish intent or authorize a change.
- Fedora offline validation: run `mv-workflow check --mapped --base origin/main`
  on the checkpoint. The private validation receipt names the exact SHA.

- The owner selected a fresh start, not the rehearsed historical archive.
  A second local disk passed an independent restore. The pre-reset manual
  pair matched the first pair and the fresh cloud export matched all rows.
  A readable local impact report is stored with recovery material. No
  production write is implied by these checks.

- Owner reconfirmed the entire reset, including historical content. Under a
  single writer the pre-change backup was verified again, the old content
  removed, empty sections created, and the original capture and sync services
  restored. Readback from Desktop, the cloud and the existing cache agreed.
  The service retained native system destinations and an empty current-day
  input. Private local receipts distinguish these from old user content.
- Recovery and sandbox source validated at
  `347e30bebafd20f1cca73d04cdeea25f4adb42fe` on Fedora 45,
  `mv-workflow check --mapped --base origin/main --expect-head <SHA>`,
  lint and test_full exit 0, PASS_LOCAL. Remote account evidence is private.

### Maintenance rehearsal

- The read-only consumer ran once against a fresh local cache. No changes were
  proposed for the empty layout. Six isolated invocations with the local model
  covered a new day, a repeat on the same day, a changed note, an unchanged
  day and week/month boundaries. Reversal and the final rows were checked.
- A rehearsal on the private historical snapshot revealed that identical
  lines inside conversations are unsafe to treat as duplicates. Protect
  those sequences, measurements and repeats at different times. No online
  action is inferred from a proposal. All evidence stays in private state.

- A second offline test advanced a synthetic copy across 31 simulated days,
  this time feeding every result to the next review. After the initial pass
  and a user edit, later passes had no remaining work. Both candidates were
  protected before expiry and when unconfirmed. Reversing the confirmed local
  expiry restored the full outline. This is a simulated clock.
- Paired copies restore locally. A local pair uses an existing authenticated
  file inventory and records no independent proof of live routing. Missing or
  changed file evidence stops generation. No unattended cloud writer exists.

- A natural sync exposed a stale Desktop pair. The review stopped before
  advancing its cursor. Native readback also showed the direct Calendar/day
  layout. The optional hook now checks for a matching pair before review and
  requests one local export if stale. Accept either dated layout without
  changing the live outline.

### End-to-end evidence

Fedora 45, source `2ba7cb42b73829c903fbb2c0b084c32e4c8b0633`.
`mv-workflow check --mapped --base origin/main --expect-head <SHA>` ran
test_full and lint, both exit 0, PASS_LOCAL. The working commands and
limitations are in [PKM.md](PKM.md).

The existing user timer triggered its real cache sync. A temporary drop-in
ran the two commands in the example with one-use guards. The host preflight
obtained a fresh local Desktop pair. The network-isolated consumer checked
the committed SQLite snapshot, wrote a paired recovery generation and
processed daily, weekly and monthly work due together on the first pass.
The sync and both commands exited 0 in the same service invocation.
The live outline needed no changes. The test hook was removed and the
original service contract, active timer and capture health were checked.

The local E5 model supplied intent scores. An audit compared its routing
decisions on archived real text with the same rules using a neutral signal.
Re-encoding every differing input reproduced those model-dependent routes.
These checks measure influence and repeatability. They do not measure
classification accuracy or long-term reliability. Counts, model inputs,
receipts, journals and backup digests stay in private storage.

## Owner-approved live activation

The owner separately authorized permanent maintenance after real write and
rollback verification. Current task uses the exclusive maintenance, API writer
lease and existing sync integration scope. The previous checkpoint remains
the source for the private reset and recovery evidence.

The disposable test branch was created in the actual outline under a private
writer lease. The full-export rate limit made repeated reads slow. A confirmed
prefix of four operations was rolled back, then the list-based readback exercised
five actual writes and five inverses, including category creation, movement,
rich-text edit, mirror and quarantine. The fixture was removed and the original
outline content, IDs, hierarchy and sibling order were checked. No user leaf
deletion was performed. Server-generated timestamps are not restored.

### Installed runtime

Fedora 45 source `e01a95a2ca8f650509159b35f9ffe0d7921a3cbd`.
`mv-workflow check --mapped --base origin/main --expect-head <SHA>`:
lint and test_full exit 0, PASS_LOCAL (131 tests). The commit was integrated
locally and pushed to main. The approved live post-sync drop-in is installed
on the existing Fedora cache service. The capture bridge was restarted on
the integrated source and health verified.

The first invocation of the actual installed service ran sync and its live
post-sync command. Both exited 0, with daily, weekly and monthly due work
covered, a verified paired backup, an applied receipt and no pending
transaction. The outline required no changes. The existing timer is enabled
and active, with a future firing time. The real disposable write/rollback
test is the evidence for nonzero mutations. No extra timer was introduced.

## Next action

Normal maintenance via the existing cache timer. Inspect private live
receipts and resolve a blocked transaction before continuing if needed.
Quarantined existing nodes remain recoverable until explicit deletion
confirmation. The remote API cannot provide a global atomic lock or restore
server-generated modification timestamps.

## Hybrid review checkpoint

The owner approved local daily routing and Codex for weekly and monthly
semantic decisions, using the existing timer. Fedora Codex CLI completed
a noninteractive synthetic semantic probe with structured output and no
tool calls. The hybrid advisor emits constrained proposals for the existing
local rehearsal and live writer. The previous backup and ownership state
remain intact. The weekly synthetic exercise returned candidate operations
which were filtered and reversibly rehearsed. A separate monthly-only
Codex turn proposed a coherent category and the isolated forward/reverse
readback agreed. The model also confirmed semantic routing and grouping in separate actual
noninteractive synthetic turns after the tool surface was disabled.

The installed service now uses the hybrid flag in its existing post-sync
drop-in. The immediate request ran in the actual Fedora user service with a
fresh cache and paired recovery package. An initial run confirmed both
weekly/monthly model periods but had no actionable rows. A follow-up added
safe read-only context for protected linked structure. The final immediate
run processed all three periods, including a real Codex turn with sanitized
structural context. Both sync and post-sync exited zero. No write was needed,
the force marker was consumed, the transaction state was clear, and no
Codex period remained due. The existing timer and capture bridge were active.

Final runtime source `46be185895687e4aadc4ab70cba3f9a7f7d97643`. Fedora 45,
`mv-workflow check --mapped --base origin/main --expect-head <SHA>`:
test_full and lint exit 0, PASS_LOCAL (135 tests). Detailed real and
synthetic receipts, content and identifiers are private.

Next action: regular hybrid maintenance on the existing timer. Daily work
remains local. Weekly/monthly use the authenticated Codex CLI, with
unavailable periods left due and protected content excluded from mutations.
Quarantine and rollback follow the previously approved writer contract.

## Automatic backlink routing correction

The owner identified a note that was excluded because API/Desktop exposed
automatic backlink locations as mirror rows. Both linked destinations and
the blank backlink containers were verified. Daily and Codex routing now
recognize this structure by matching the original's forward links. Linked
notes can receive a managed view while preserving existing backlink rows,
and URL addresses are removed from the Codex projection. Unknown mirrors
and deletion/edit of linked notes remain protected. Offline tests cover
positive recognition, ordinary mirrors, missing forward links,
idempotence and reversal. A private rehearsal on the actual note returned
an accepted Codex routing proposal. Fedora 45 source
`27b223b9d00ff23f9f5fa447315c8ad71002115f` passed the mapped local
lint and full suite (137 tests), exit 0. The installed post-sync service
then completed a real owner-requested review with one acknowledged
Codex-managed mirror in the active section. Independent authenticated
cloud readback matched the applied journal, preserved the original
source ID, content and location, and preserved both existing automatic
backlinks. The owner-private ledger records the new managed mirror.
The post-write snapshot was also checked for idempotence in the daily
and Codex planners. The force marker was consumed, the transaction is
clear and the existing timer and capture bridge remain active.

Next action: regular hybrid maintenance on the existing timer. No
additional manual rearrangement is necessary for the verified note.

## Linked-topic architecture refinement

The owner identified linked topic branches that remained in the loose Notes
root. Monthly Codex review now recognizes topic branches with only empty
rows and verified automatic backlinks. It can assign them to coherent
managed categories under Riferimenti, including single linked topics,
without rewriting the targets or their children. Unit tests cover correct
classification, preservation, reversal, and protection of user content or
attachments. A private rehearsal of the actual outline returned two
accepted topic-group proposals. Fedora 45 source
`0a64a1b389fb999e4c5520e269ecf80fc7628b47` passed the mapped
local lint and full suite, exit 0. The installed real post-sync review
accepted both topic-group proposals, created two managed categories
and moved the two existing topic branches. The four physical writes
were acknowledged. Independent authenticated cloud readback verified all
preexisting node identities, original text, links and both backlink
locations, with only the two topic parents changed. The loose Notes
root no longer contains eligible linked topics. The force marker was
consumed, the transaction is clear and the existing timer is active.

Next action: regular monthly topic classification via the installed
hybrid maintenance. Do not recreate already organized topic branches.

## Secondary category classification

The owner approved multiple pertinent secondary placements using native
mirrors and preserving one canonical reference. The initial monthly planner
admitted eligible canonical reference topics, validated the requested
primary/secondary distinction, reused managed categories and capped secondary
locations at two. A private rehearsal returned the two owner-requested
perspectives for the actual subject. Initial offline tests verified the cap, duplicate
prevention, owner requests, reuse and rollback. A real isolated API fixture
with a topic, two mirrors and a shared child proved text changes both from
a mirror and from the original propagate to all three locations. All
temporary nodes were removed and the preexisting outline was verified.
Fedora 45 source `8693a482db607fe1bd616235b31eb917db141e2b`
passed mapped lint and full tests (141 tests), exit 0. The installed real
review accepted both secondary proposals and acknowledged four writes:
two new managed categories and two mirror roots. Independent authenticated
cloud readback confirmed the unchanged primary, the same origin ID and
content in each secondary view, and the same shared child IDs. The cap
prevented further secondary proposals. The next sync read the complete
updated outline, returned not_due with zero writes, and the native Desktop
backup agreed with the cache. An isolated restore of that post-change
package verified all mirror relationships. The existing timer and capture
bridge are active.

## Secondary classification by semantic usefulness

The monthly planner now revisits eligible subjects regardless of the number
of existing mirrors. Codex decides which additional paths are useful, including
the option of leaving the outline unchanged. A focused request can select a
subject without suggesting categories. It preserves the periodic review
clocks and excludes unrelated work. Operational batch limits remain in force.

Fedora 45 source `fe578eea446f9b4b265d65d494cf8da55d2eba2b` integrated
by local fast-forward and pushed to main.
`mv-workflow check --mapped --base origin/main --expect-head <SHA>` ran
lint and the full suite (144 tests), both exit 0, PASS_LOCAL. The offline
tests cover three additional categories in one pass, six across batches,
repeated proposals, rollback, protected branches and a focused no-op.

The installed hybrid service ran one focused monthly Codex call with no
suggested destinations. The private request digest matched the reconstructed
input. The model chose one existing category and the writer acknowledged
one new native mirror. Authenticated readback confirmed one original and
three secondary locations with the same content and child IDs. The original
mirror index and shared modification time changed. All pre-existing IDs,
links, positions and content survived. No pending transaction remained.
The next sync reported no work due and zero writes. Its cache matched the
live result and the newly verified native backup, including all three views.
The existing timer stayed enabled and active. Private evidence stays outside Git.

## Subject and event distinction

The previous placement passed structural checks but reflected an interaction
mentioned in another note. The owner clarified the classification. The current
outline had additional unrelated material, so a scoped correction used a fresh
paired backup and verified the original creation receipt, ownership, incoming
links and cloud revision. Only the generated mirror was removed. Its private
intent and readback, the updated ledger, subsequent sync and verified Desktop
backup preserve the evidence. Recreating that view would allocate a new ID.
No existing note or backlink was removed.

Fedora 45 source `6b0b6e9e56ca0f2a79fda1cfc670e968e97f4264` integrated
locally and pushed to main. `mv-workflow check --mapped --base origin/main
--expect-head <SHA>` ran lint and all 146 tests, exit 0, PASS_LOCAL.
The installed advisor completed a focused read-only Codex review on the
verified pair with no event context and no proposed changes. The private
prompt digest matched. The planner rejected the corrected association by
both its category ID and its name. Independent API readback confirmed the
remaining mirrors share the canonical subject and children. The linked event
was still reachable through its original backlink. Later unrelated additions
did not change any record from the verified post-correction outline.

## Incremental weekly and monthly decisions

The planner reuses acknowledged per-node decisions, including decisions
with no edits. It keeps weekly and monthly coverage separate. New comparison
material can still be matched against previously reviewed items. An unchanged
outline with no due transition or explicit focus bypasses the remote advisor.
The installed timer, writer and recovery rules are unchanged.

Fedora 45 source `54fc43543492934ef27106abd278a458d506b237` integrated
locally and pushed to main. `mv-workflow check --mapped --base origin/main
--expect-head <SHA>` ran lint and all 150 tests, exit 0, PASS_LOCAL.
Offline tests exercised repeated periods without model launches, changes,
comparisons, time thresholds, failed calls, deferral and post-write reuse.

The prior focused no-change decision was matched to its private receipt,
paired backup and current authenticated subject. Only this confirmed decision
was carried into the live ledger. After the quiet interval the installed
selector included the subject for monthly review without that entry. With
the entry the same snapshot omitted the subject from weekly, monthly and
combined requests, including read-only context. This was an input check
without another model call or live write. The ordinary sync and post-sync
exited zero with no period due. No future timer event was simulated as live.

Next action: regular incremental reviews on the existing timer.
