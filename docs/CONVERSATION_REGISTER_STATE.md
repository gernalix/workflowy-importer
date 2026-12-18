# Conversation register — durable task
Owner: chatgpt-web; task workflowy-conversation-register-20261218; base 77af547d44b29c9363518f73d0902ce294f4185f. Scope: read-only conversation metadata projection, calendar link registry, protection of generated nodes, and existing sync hook. No source archive or semantic planner changes beyond the ownership guard; no new scheduler, no historical backfill, no public sharing, no GitHub Actions.
- [x] Verify existing Fedora archive and prior PKM task integrated.
- [x] Implement and pass four targeted offline tests for metadata, deduplication, calendar routing, and guarded readback.
- [ ] Integrate and verify runtime hookup.
- [ ] Verify Web freshness, Codex titles and deep links; report Cloud coverage separately.
Next action: run mapped Fedora validation on candidate, integrate locally, then perform authenticated apply and verify real link readback.
