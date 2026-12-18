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

## Next action

Verify the corrected dry-run hook on the existing Fedora cache sync.
Measure which classifications depend on the local model
using an authenticated historical snapshot. Remove the runtime test hook,
then document evidence and integrate on Fedora. Do not repeat the cutover
or activate periodic maintenance permanently.
