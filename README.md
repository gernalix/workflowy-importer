# workflowy-importer

A small, safety-first toolkit around the official Workflowy API.

It started as a Markdown importer and now also provides a local automation layer (`wf`) for backup/cache, quick capture, mirrors, routing, ChatGPT capture, external-event ingestion, PersonalHub deep links, reviews and other workflows.

Start with [the task index](docs/START_HERE.md). See [AUTOMATIONS.md](AUTOMATIONS.md)
for Fedora workflows and [the Oracle projection](docs/ORACLE_PROJECTION.md) for
SQLite/Datasette and the Calendar-day feed.

## Install

Requires Python 3.11+. This Fedora setup uses the global Python environment; project-local virtual environments are intentionally not used.

```bash
git clone https://github.com/gernalix/workflowy-importer.git
cd workflowy-importer
sudo dnf install python3-httpx python3-markdown-it-py python3-cryptography
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
python3 -m workflowy_importer.bridge_cli --help
```

The systemd templates set `PYTHONPATH` themselves and execute `/usr/bin/python3 -m workflowy_importer.bridge_cli`, so they do not depend on a `.venv` or a project-specific Python interpreter.

## API key

On Fedora, automatic mode uses the 1Password reader whenever its command or
configuration is present. The reader selects only `WORKFLOWY_API_KEY` from
`FEDORA_WORKFLOWY_ENV`. Missing permissions, an unavailable keychain or a
broken profile stop the operation. The reader controls refresh and expiry.
Use `--credential-provider 1password` to require this path on any machine.
Only reference metadata belongs in configuration. Keep secrets out of Git
and command arguments.

For a host without this reader or its configuration the compatibility order is:

1. a systemd credential named `workflowy-api-key` from `$CREDENTIALS_DIRECTORY`;
2. the desktop Secret Service/libsecret entry identified by `application=workflowy-importer`, `credential=workflowy-api-key`;
3. the legacy protected file `~/.config/codex/secrets/workflowy-api-key`
4. an already-set ephemeral `WORKFLOWY_API_KEY` environment variable.

The legacy providers are kept only for migration/backward compatibility. New operational Fedora setups must configure the appropriate 1Password runtime from the first configuration. Existing native Secret Service or systemd credential providers remain compatibility paths until their consumer migration is verified. The program never prints or persists the key.

For an explicitly required legacy Secret Service migration only, store the key without putting it on a command line:

```bash
secret-tool store --label='Workflowy API key' application workflowy-importer credential workflowy-api-key
```

Enter the value on stdin when prompted. Verify the new provider before deleting any legacy file.

Use `--credential-provider` (or `WORKFLOWY_CREDENTIAL_PROVIDER`) to force one provider and fail closed instead of falling back.

## Markdown importer

Dry-run:

```bash
workflowy-import-md ~/Documents/my-vault --dry-run
```

Import:

```bash
workflowy-import-md ~/Documents/my-vault
```

Import below Inbox:

```bash
workflowy-import-md ~/Documents/my-vault --parent inbox
```

Import below a Workflowy node URL or custom shortcut:

```bash
workflowy-import-md ~/Documents/my-vault \
  --parent 'https://workflowy.com/#/xxxxxxxxxxxx' \
  --root-name 'Imported knowledge'
```

### Import safety

- Dry-run needs no key and performs no writes.
- One tracked root is created per import.
- Re-running unchanged input is a no-op.
- If source content changed, a normal rerun stops rather than duplicating data.
- `--replace` builds the new tree completely before deleting the previously tracked root.
- Interrupted initial/replacement imports are journaled and reconciled on the next run.
- Read-only API calls may retry transient errors; mutations are not blindly replayed after ambiguous network failures.
- Ambiguous internal links are never guessed.

Default import journals live outside the Markdown source in the private directory
`~/.local/state/workflowy-importer/imports/`, keyed by the canonical source path.
Source folders and downloaded archives cannot supply authoritative recovery state.
If only an old adjacent `.workflowy-importer-state.json` (or file sidecar) exists,
the importer stops before credential access or remote operations. Preserve that
journal and review its provenance and node IDs before moving it to the reported
private path or explicitly selecting it with `--state-file`. Never discard a
journal and start over merely to bypass this guard: that can duplicate imports.
An explicit `--state-file` is a trusted recovery capability, including permission
to delete nodes listed in pending cleanup records. A valid private journal takes
precedence over adjacent source files, which remain untouched.

The importer intentionally uses transactional whole-root replacement rather than risky in-place mutation. Machine-side incremental behavior is provided by the cache/event bridge; Markdown source refresh remains explicit with `--replace`.

### Markdown mapping

| Markdown/source | Workflowy result |
| --- | --- |
| directory | parent bullet |
| `file.md` | file-name bullet |
| `# H1` | H1 node |
| `## H2` | H2 node |
| deeper headings | H3 node while preserving hierarchy |
| `- item` | bullet |
| numbered item | bullet preserving numeric marker |
| `- [ ]` / `- [x]` | open/completed todo |
| `> quote` | quote block |
| fenced code | `Code` parent plus code-block children |
| bold/italic/strike/inline code | Workflowy-supported inline HTML |
| external Markdown link | hyperlink |
| `[[Page]]`, `[[Page#Heading]]`, `[[Page|label]]` | Workflowy node hyperlink when uniquely resolvable |
| `[label](page.md#Heading)` | Workflowy node hyperlink when uniquely resolvable |
| YAML front matter | preserved below a `Front matter` node |

Images/attachments are not uploaded: the public Workflowy API currently exposes node operations, not a binary-upload endpoint. Markdown image syntax is preserved as text.

## `wf`: the simple local interface

Think of `wf` as a remote control for Workflowy. A human, a shell script, Codex or another local service can all use the same commands instead of each reimplementing API access.

Examples:

```bash
# Put one thought in Inbox
wf inbox "idea da sistemare"

# Put a task directly in Today
wf today "Controllare PersonalHub"

# Create below a shortcut/node
wf add "Bug: Places riapre Home" --parent ph

# Search the machine cache
wf sync
wf find "PersonalHub"

# Generate/print the deep link for a node
wf url NODE_ID

# Complete, move or mirror a node
wf done NODE_ID
wf move NODE_ID today
wf mirror NODE_ID today

# Full backup
wf backup ~/Documents/Workflowy/backups/manual.json
wf backup ~/Documents/Workflowy/backups/manual.md --format md
```

The native Workflowy search remains the right tool for normal human searching. The SQLite cache exists for programs: deduplication, history/diffs, joins with PersonalHub, offline processing and avoiding repeated full API reads.

## Native Workflowy Desktop MCP

The native Desktop MCP is preferred for **explicit, guarded bulk renames**
when it is configured and available. Existing Markdown import, capture, mirror,
cache, backup and automation commands retain their existing API contracts.
No additional service, browser automation, open port or scheduler is needed.

On Fedora use the installed global Python MCP SDK (optional dependency
`mcp>=1.27,<2`; install it through the ordinary approved dependency workflow
if absent). Keep Workflowy Desktop running, enable **Settings → MCP → Local MCP**,
and copy the current Connection Link. From the canonical checkout:

```bash
export PYTHONPATH="$PWD/src"
python3 -m workflowy_importer.bridge_cli mcp-configure --apply
python3 -m workflowy_importer.bridge_cli mcp-status
```

Setup verifies the local MCP handshake and delegates any change to the
separate operator command `~/.local/bin/op-runtime-set`. An unchanged link
needs no write. For a change use a local foreground terminal. Confirm in
the desktop app and enter `SI` only after checking the field and version.
The helper manages its own five-minute timeout. A missing mapping blocks
setup. Use `--prepared-create` only for an explicitly preassigned empty
profile. The existing Workflowy profile is assigned. Account access for
the bridge stays read-only. After
an uncertain response, verify the existing value before making any change.
The helper stores the link in the
dedicated scoped 1Password reference `FEDORA_WORKFLOWY_MCP`, field
`WORKFLOWY_MCP_URL`. The existing `FEDORA_WORKFLOWY_ENV` API/capture entry
is not changed. The host reference file contains routing metadata only.
The link is never printed, written into Git/config, or passed as an argument.
The transport accepts only `http://127.0.0.1:<port>/mcp/<token>`, with the
documented port range 1024–49151, no proxies or redirects. Repeat explicit
setup after rotating the link. To test a copied link without saving it,
use `mcp-status --clipboard`. Do not paste the connection link into chat.

For guarded renames prepare a private JSON file (not tracked by Git):

```json
{
  "parent_id": "00000000-0000-4000-8000-000000000001",
  "edits": [
    {
      "id": "00000000-0000-4000-8000-000000000002",
      "expected_name": "Current exact name",
      "name": "Replacement name"
    }
  ]
}
```

```bash
python3 -m workflowy_importer.bridge_cli rename-nodes /path/to/plan.json
python3 -m workflowy_importer.bridge_cli rename-nodes /path/to/plan.json --apply
```

Use one verified direct parent per plan (the REST root sentinel is `"None"`),
1–1024 distinct full UUIDs, and exact API names. The preview checks the
cloud preconditions without writing. Apply selects native MCP in automatic
mode, checks the corresponding Desktop names before writing, and reads back
the changes from REST. If no native reference is configured or its local
listener is definitively unavailable, REST is used. Invalid credentials,
inconsistent Desktop/cloud data or an uncertain mutation stop the operation;
they never cause automatic replay. Use `--backend mcp` to require native
or `--backend rest` to select REST explicitly. The native route refuses
names it cannot compare exactly (including any representation mismatch in
rich text); use the existing REST path where appropriate. This is not a
transaction or a global concurrency lock; run one writer per target.
Results report counts and timing, not private names.

### Reproducible live benchmark

```bash
python3 -m workflowy_importer.bridge_cli benchmark --nodes 16 --apply
python3 -m workflowy_importer.bridge_cli benchmark --nodes 1024 --apply
```

This opt-in command creates a uniquely named disposable root, compares 16 REST
sequential/parallel edits and native individual/bulk edits, checks native
readback for native writes and verifies the cloud through REST. It reports
elapsed seconds and extrapolated nodes/minute; it does not claim a sustained
60-second throughput. The exact test tree is deleted only after a cleanup
guard passes; if the fixture changes unexpectedly or its state is ambiguous,
inspect the reported synthetic fixture label rather than blindly retrying.
No benchmark is run by unit tests, sync or ordinary bridge commands.

Manual Fedora benchmark, 2026-12-02 (prior to packaging this client):

| Method | Nodes | Mutation time | Extrapolated local / write rate |
|---|---:|---:|---:|
| REST sequential | 16 | 2.8718 s | 334/min |
| REST parallel (4) | 16 | 0.8975 s | 1,070/min burst |
| OpenCode Browse batch | 16 | 1.955 s | 491/min |
| Native individual | 16 | 0.1646 s | 5,831/min |
| Native bulk | 16 | 0.0363 s | 26,420/min |
| Native bulk | 256 | 0.6113 s | 25,128/min |
| Native bulk | 1024 | 1.9468 s | 31,560/min |

The 1024-edit native sample was confirmed on the cloud in 9.2294 seconds
including mutation and local verification, equivalent to approximately
6,657/min. All 1025 fixture nodes were removed, verified by REST HTTP 404.
REST advertised a 300-update rate-limit window; the burst rates do not
override that limit. The benchmark implementation is separate from this
historical measurement.

## Curated semantic links (local, reversible)

The optional `tools/workflowy_semantic_discover.py` analyzes a **user-owned JSON
backup locally**, using an ONNX multilingual embedding model installed separately
in the workstation cache. It only emits a private candidate report, **never writes
any Workflowy nodes**, and its similarity scores are not considered authorization
to create links. Human-reviewed ID pairs and concrete rationales are required.

Run `tools/workflowy-semantic --install-packages` to provision the optional
runtime, then use `tools/workflowy-semantic` with the discovery script's
arguments. It uses an installed CPython 3.12 interpreter and a flat package
directory shared with FEU. `--check-runtime` checks the loaded library versions
and a synthetic token without opening an export or a model. The installed
Workflowy commands use their regular Fedora runtime.

`tools/workflowy_semantic_round2_plan.py` compares the verified original backup,
the previous local edit plan and those explicitly curated pairs. It prepares note-
only changes: reciprocal HTML links, plus removal of **only** lexical topic tags
appended by the first-pass tool (never preexisting/user tags). It adds no tags.

The existing `tools/workflowy_semantic_enrich.py apply|rollback|verify` then
performs authenticated, per-node compare-before-write updates, appends a durable
private journal and verifies against a fresh API export. Backups, candidate
reports, plans and journals must stay outside Git; never send account text to
the hosted model repository. A `null` note may restore as an empty note because
the current API does not expose an exact null-note restoration operation.

## Automatic classification

Copy `rules.example.json` to:

```text
~/.config/workflowy-bridge/rules.json
```

Then:

```bash
wf route "Bug PersonalHub: Places riapre Home"
```

Rules are deliberately conservative:

1. explicit deterministic rules are checked first;
2. an optional external classifier may handle unmatched items;
3. classifier output is accepted only above the configured confidence threshold;
4. otherwise the item stays in Inbox.

So an ambiguous note is not silently filed in the wrong project.

## ChatGPT → Workflowy

### One conversation from an account export

```bash
wf chatgpt conversations.json \
  --conversation-id CONVERSATION_ID \
  --parent inbox
```

This selects one conversation from the normal ChatGPT account export instead of importing the entire archive.

### The currently open browser chat

Run:

```bash
wf serve
```

Before deploying the authenticated capture adapter, configure a **dedicated**
`WORKFLOWY_CAPTURE_TOKEN` in the existing Fedora 1Password runtime reference
`FEDORA_WORKFLOWY_ENV`. Use a random key with at least 256 bits of entropy,
encoded as 43–128 base64url characters; never reuse the Workflowy API key.
The adapter retrieves only this field through `op-credential`, with no legacy
or inherited-environment fallback. Missing/invalid pairing configuration prevents
the listener from starting. This source change does not create a vault entry,
install dependencies, restart the current bridge or migrate existing clients.

Load `browser-extension/` in Chrome/Chromium 106+, open its options and enter the
dedicated capture pairing key from 1Password. It is held only in trusted extension
session storage; pair again after a browser restart or extension reload. Then click
the action while the desired ChatGPT conversation is open.

The extension authenticates the fixed loopback bridge before reading that open
conversation, then sends an authenticated, encrypted capture. Neither the pairing
key nor plaintext conversation travels in the HTTP request. The extension never
receives the Workflowy API key; the local bridge performs the authenticated write.
The content script and web page never receive either key. Other HTTP clients must
implement the same capture protocol; unauthenticated JSON POSTs are rejected.
The direct `wf inbox` and other CLI commands retain their existing credential flow.

Pairing-key rotation requires a separately authorized bridge restart and new
browser pairing. A failed capture may have already written remote nodes; check
the destination before trying again. There is no automatic mutation retry.
See [the capture protocol](browser-extension/CAPTURE_PROTOCOL.md) for the wire contract.

The account-export route remains the stable fallback if ChatGPT changes its web DOM.

## PersonalHub deep links

Workflowy node IDs can be converted to stable Workflowy URLs. The tool can therefore enrich a selected table/column of a local PersonalHub SQLite database.

Always preview first:

```bash
wf sync
wf personalhub-links ~/path/to/personalhub.db \
  --table TABLE \
  --name-column NAME_COLUMN \
  --url-column workflowy_url
```

Only exact case-insensitive names that correspond to exactly one Workflowy node are considered. Ambiguous matches are skipped.

Apply only after inspecting the count:

```bash
wf personalhub-links ~/path/to/personalhub.db \
  --table TABLE \
  --name-column NAME_COLUMN \
  --url-column workflowy_url \
  --apply
```

Use `--create-column` only when you intentionally want the program to add that column.

## C3 boundary

Workflowy is personal capture/import infrastructure only. C2/C3 project-work
control and lifecycle writers are retired; roadmap sync, manual ordering,
launch/recovery routes and their systemd units must remain inactive. Personal captures, mirrors,
ChatGPT import and external-system adapters remain independent of C3.

## External systems

A common JSON-event adapter is available for:

```bash
wf ingest github event.json
wf ingest activitywatch event.json
wf ingest personalhub event.json
wf ingest calendar event.json
wf ingest gmail event.json
wf ingest generic event.json
```

Events are recorded in the local cache with an external ID/hash so repeated ingestion can be detected. Routing decides where a useful event belongs in Workflowy.

This keeps GitHub, ActivityWatch, PersonalHub, Calendar and mail selection logic outside the Workflowy client while giving them one common destination interface.

## Reviews, resurfacing and cleanup

```bash
# Weekly summary
wf weekly-review --days 7 --parent today

# Mirror a few old/open notes back into view
wf resurface --older-than-days 180 --limit 3 --parent today

# Find likely duplicate titles; report only
wf dedupe

# Preview explicit normalization rules
wf normalize --rules ~/.config/workflowy-bridge/rules.json

# Apply them only when intentionally requested
wf normalize --rules ~/.config/workflowy-bridge/rules.json --apply

# Preview old completed items eligible for archive
wf archive-completed --older-than-days 90 --archive-target archive

# Actually move them
wf archive-completed --older-than-days 90 --archive-target archive --apply
```

No bulk duplicate merge is attempted automatically.

## Project index

```bash
wf projects --root ~/projects --parent inbox
```

Workflowy does not provide reliable portable local-file links, so local paths are recorded as plain text. Git remotes are recorded when available.

## Workflowy as an automation control panel

`wf control` can inspect a chosen Workflowy node for children named:

```text
RUN: action-name
```

Only action names explicitly mapped to argv arrays in the local config may execute. There is no shell evaluation. Unknown actions remain untouched; successful actions are completed and receive a capped output child.

This provides a human-in-the-loop control surface without turning arbitrary Workflowy text into executable commands.

## Readwise / Reader

No custom bridge is needed for the normal Readwise use case: Readwise already provides a native Workflowy export/integration. Use that rather than duplicating highlight synchronization in this project.

## Runtime architecture

The canonical client, capture and cache runtime is the ThinkPad/Fedora workstation.

This is intentional: the workflows in this repository are primarily used while the workstation is already active (browser/ChatGPT capture, PersonalHub data, ActivityWatch, local Markdown and `~/projects`). Keeping the Workflowy bridge, API key, cache and timers on the same machine avoids a second deployment, SSH tunnels, duplicated configuration and cross-machine failure modes.

The Oracle VM owns only the separate [projection job](docs/ORACLE_PROJECTION.md);
it does not run a duplicate Fedora automation stack. A common repository does not
change either deployment.

Missed scheduled work does not require a 24/7 host: the provided systemd timers use `Persistent=true`, so a backup or weekly review missed while the ThinkPad is powered off can run after the machine becomes available again.

## Optional Fedora automation

Templates live in `deploy/systemd/` for:

- localhost capture bridge;
- periodic cache refresh;
- daily JSON backup;
- weekly review.

They are repository templates only until explicitly installed/enabled on the Fedora account.

## Live smoke test

```bash
workflowy-import-smoke
```

It creates disposable Workflowy data, verifies import, completed todos, internal links, no-op rerun, the replacement guard and replacement, and cleans up tracked smoke roots.

## Tests

```bash
python -m unittest discover -s tests -v
```

Run verification locally on Fedora; GitHub Actions is disabled.
Offline tests also require Node.js 22+ for real WebCrypto/Python interoperability
and fake Chrome worker/options tests. They use synthetic keys and fake HTTP/API
clients, never a real browser profile, vault or Workflowy account.

## Project release number

Root `NV.txt` is the project release source. The source checkout and the existing
editable Fedora installation read this file directly. Interactive `wf` and
`workflowy-import-md` commands display NV on stderr before output; stdout,
redirected commands, services and logs retain their existing contract. A missing
or invalid source displays `NV unavailable` only interactively. Ordinary commits
retain NV; deliberate releases increment once and reconcile the integrated SHA
through MegaVault. Initial adoption preserves registry version 1.
