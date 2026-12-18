# Forward-only ChatGPT / Codex conversation register

Decision 2026-12-18: publish only conversations created from local midnight
in Europe/Copenhagen. No historical import; title and private deep link only.
The source is read-only Prompt History for ChatGPT and native Codex thread
state for actual titles and creation times. ChatGPT's date is the earliest
indexed message; incomplete source histories cannot prove native creation.
Attached Codex child threads are excluded. Cloud-only coverage is unverified.
The register does not fetch/export chats or manage browser credentials.

One managed Conversazioni AI section under each native Calendar day, keyed
by its date, and one managed link per source UUID. Use the existing
Workflowy writer and cache mappings; no separate scheduler or archive.
Readback confirms each remote write, incomplete creates are not blindly
replayed, and externally edited/moved/deleted managed nodes stop the run.
The semantic planner must leave managed register subtrees alone. Source
records are private and must never be logged or committed.

Preview (no remote mutation): from the repo use PYTHONPATH=src
`python3 -m workflowy_importer.conversation_register --cache "$CACHE" --bindings "$BINDINGS"`.
Add --apply only for the existing Fedora timer integration after local tests
and authenticated verification. No new timer; retain the existing cache sync
and semantic maintenance. Back up into the existing cache snapshot before
writes and refresh the cache from live readback after successful writes.
A stale source cannot be treated as evidence of complete coverage.

Workflowy automatically links addresses inside a title. Replace any embedded
URL in the display label with [link] to preserve one clickable conversation
link; the source title remains unchanged.
