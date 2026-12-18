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

## Next action

Execute the approved cutover under the single-writer guard, preserving native
system destinations and all backup material. Read back Desktop and cloud
state, then validate maintenance on isolated data only.
