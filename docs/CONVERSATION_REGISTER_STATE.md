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

## Link canonicalization follow-up
Owner chatgpt-web, task workflowy-conversation-register-link-canonicalization-20261218, base ae93afea7ae9ca4f0e6a79a1402ed38dbf2216e2. Scope: only rendering and recovery of a previously pending generated node. Sixteen conversation nodes exist; the last pending node's distinct source marker, parent and conversation href were verified remotely. Workflowy auto-linked an embedded URL in the title into a second anchor. Replace embedded URL in label with [link], preserve the primary URI and node identity. Next action: test, integrate and reconcile pending node, then enable existing timer.

## Installed and verified 2026-12-18
Owner chatgpt-web, receipt task workflowy-conversation-register-receipt-20261218, base 0c7d1d49c4ef40eb1129f1f8d56bec6cb7281008. Scope: documentation and runtime evidence only.
Source 0c7d1d49c4ef40eb1129f1f8d56bec6cb7281008 integrated by local fast-forward into main, verified remotely. Mapped Fedora lint and full suite exit 0, PASS_LOCAL (six register-specific tests). Authenticated apply completed with readback, including repair of the existing pending link without duplication. A second apply returned zero creates, updates and deferrals, all source mappings confirmed and no pending write; live cache matched the managed conversation count. The installed 50-conversation-register.conf drop-in precedes the existing semantic maintenance hook; existing 30-minute timer is active and enabled. This verifies manual real apply and timer configuration, not a future timer firing or link-click behavior on other devices. No historic backfill, additional scheduler or public shares. Cloud-only Codex coverage and source freshness remain separate and unverified; a missing day creation is tested offline but not yet observed live. Source timing depends on the existing collectors. The register hook failure remains visible in journal, but is ignored by systemd so it cannot block semantic maintenance. No new Kuma health signal installed.
Next action: observe the next natural sync cycle and verify Cloud-only source coverage; do not infer completeness from a successful projection.

## Native Codex title correction — 2026-12-18
Owner chatgpt-web, task workflowy-register-native-titles-20261218, base 37d272e2dc3e7db7c32df7361ccb2ac8c9d061bb. Scope: title selection only, existing managed node name updates, and documentation; no link, ID, calendar, scheduler or history changes.
Native state inspection confirmed raw title equals the initial prompt in affected threads, while name matches session_index thread_name exactly. Prefer name, fall back to index, and never publish raw prompts. Existing blank unused threads are ignored; started untitled threads wait for the real name using a temporary label.
Next action: run local mapped validation, integrate, apply existing register and independently compare affected node IDs and hrefs before/after.

Receipt 2026-12-18: owner chatgpt-web, receipt task workflowy-register-native-titles-receipt-20261218, base 3bcc70b6d0ad46638c56d1b126fc702f5efb2b3a. Documentation only. Source base integrated by local fast-forward and remote verified. Mapped Fedora lint and full suite exit 0; seven focused tests passed. Authenticated projection updated the existing Codex labels in place and added the newly eligible named thread; independent cache readback matched the native names and exact prior node IDs and hrefs, no pending mappings. No changes to the existing timer. No AI-based fallback title synthesis was required because every active thread had a native display name; a started unnamed thread uses a neutral temporary label rather than a raw prompt. Next action: normal existing timer cycle; Cloud-only coverage remains unverified.
