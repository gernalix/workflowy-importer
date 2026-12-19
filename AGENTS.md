# workflowy-importer

Read this file and [the task index](docs/START_HERE.md) in full, then only its
applicable sections. Consult the capsule for verification. Keep Markdown/model/link
conversion, API/credential access, cache/event persistence and CLI argument parsing
separate. Reuse existing clients and storage writers; never replay an ambiguous remote mutation or guess an internal link.

Fedora owns the client, capture and cache runtime. The Oracle projection keeps
its existing separate writer and deployment. Use global Python, isolated task worktrees and the
installed Git writer. Offline tests use PYTHONPATH=src and fake clients. Do not
run live smoke, collectors, import/replace, browser capture, semantic enrichment
or service installation as verification. Historical C2/C3 routes stay retired.

Configured FEDORA_WORKFLOWY_ENV uses 1Password exclusively and fails closed;
never substitute a legacy key after vault failure. Preserve cache, source
archives, remote nodes, import journals and PersonalHub data. Never log keys,
cookies, private chat bodies or browser profile data. A source merge does not
prove deployment or a successful remote import.

For explicit bulk renames use the guarded native-first rename-nodes route in
router.py; do not silently reroute import, capture or existing automation
mutations. The dedicated MCP link lives in FEDORA_WORKFLOWY_MCP; never log
it. A failed or ambiguous patch is never replayed through REST. The
benchmark is an explicit live operation, not part of offline verification.
