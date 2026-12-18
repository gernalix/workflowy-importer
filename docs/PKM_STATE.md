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
- No reset, cloud edits, new schedules or activation have been authorized.
  The original outline must remain intact pending an explicit decision.

## Next action

Check attachment bytes, reconcile native and API structures, and rehearse
a complete isolated reconstruction. Record exceptions privately before
considering any change to the live outline.
