# Workflowy restore acceptance: mirror order, internal links, and files

Use this before claiming a backup supports a complete restore. This is a
checklist, not a restore command. Do not reset the live outline based on
matching node counts or a ZIP that opens.

## Offline rehearsal

Use synthetic nodes and mock files. Create two branches; put a cross-branch
mirror between ordinary siblings, including one completed sibling. Include
two internal links and two distinct files with the same filename.

- Map old to new node IDs, including mirror IDs. Check each mirror's returned
  origin, then read back the ordered sibling IDs including completed nodes.
  [Workflowy's API](https://workflowy.com/api-reference/#mirror-a-node) creates
  mirrors at top or bottom. A numeric position on
  [Move](https://workflowy.com/api-reference/#move-a-node) can restore an
  interleaved position after ordinary nodes exist. Target the mirror ID to move
  its location; a mirror used as destination parent redirects to its origin.
- Verify that both internal links resolve to the mapped targets. Report
  original timestamps and external sharing separately rather than implying
  that recreating nodes preserves them.
- [The separate file ZIP](https://blog.workflowy.com/files-export/) excludes
  files on bullets the account does not own. Classify references as
  owned and verified, externally owned, or unresolved. Match each owned
  reference to a ZIP entry using evidence beyond the basename where names
  collide. A reference is not proof of a recoverable file.

## Bound the live check

Read an already approved snapshot to inspect backup fidelity. `wf backup`
writes the export **and refreshes the configured SQLite cache**; it is not a
read-only inspection. A later authorized fresh restore belongs in an isolated
branch or test account, with the original intact. Confirm ordering, mirror
identity, link targets and file mapping against the same snapshot. No live
restore is established by this checklist or the offline ordering example.

### Verify capture and shortcuts, not just node titles

Before an approved bulk move, record top-level IDs and order and identify
active Inbox, Calendar, shortcut targets and shared roots if used. In the
isolated acceptance rehearsal, invoke each required shortcut or capture
route with a synthetic marker and verify exactly one item lands in its
intended active destination. A restored node title is not proof of routing.
[Email capture](https://workflowy.com/help/email-to-workflowy/) requires its
configured destination and an approved sender; test it only with separate
authorization and never record the destination email address in docs.
