# Conversation register — durable task
Owner: chatgpt-web; task workflowy-conversation-register-20261218; base 77af547d44b29c9363518f73d0902ce294f4185f. Scope: read-only conversation metadata projection, calendar link registry, protection of generated nodes, and existing sync hook. No source archive or semantic planner changes beyond the ownership guard; no new scheduler, no historical backfill, no public sharing, no GitHub Actions.
- [x] Verify existing Fedora archive and prior PKM task integrated.
- [x] Implement and pass four targeted offline tests for metadata, deduplication, calendar routing, and guarded readback.
- [ ] Integrate and verify runtime hookup.
- [ ] Verify Web freshness, Codex titles and deep links; report Cloud coverage separately.
Next action: run mapped Fedora validation on candidate, integrate locally, then perform authenticated apply and verify real link readback.

## Runtime follow-up
Owner chatgpt-web, task workflowy-conversation-register-runtime-20261218, base 144c42953270acaeb2821456e2b23290f2512b25. Scope: link entity normalization, rate-limit reduction, existing post-sync drop-in and runtime proof; no historical import or additional scheduler.
Initial source integrated on Fedora with mapped lint/full-suite PASS_LOCAL. Initial confirmed ChatGPT entry and section; a Codex entry was created with exact displayed title and URI but the API canonicalized HTML entities, so strict raw readback stopped. The pending mapping must be reconciled, not replayed.
Next action: validate entity-aware readback and install existing timer drop-in after successful real projection.
