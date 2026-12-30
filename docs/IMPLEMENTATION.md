# Implementation Plan And Record

This English record replaces the initial German design. The selected architecture is the custom integration **garmin-shopping-list-bridge**, not a separately hosted service.

## Phases

| Phase | Deliverable | Status |
| --- | --- | --- |
| 1. Platform/security research | Compare HA token scopes, transport options, HTTP views and to-do APIs | Complete; references in README |
| 2. Embedded bridge | Fixed-list config flow, admin credentials, authenticated bounded endpoints, durable receipts | Implemented; 32 contract tests and 13 real-HA tests pass |
| 3. Watch state machine and UI | Cache, queue, operation IDs, retry/age/conflict rules, credential isolation and full-screen list | Implemented; 26 simulator tests pass using `fr965` |
| 4. Watch UI/provisioning | Button UI, details/status, settings and private sideload tooling | Implemented; targeted SDK compilation passes |
| 5. Target device verification | Compile/simulate `fr965`, install on physical 965, measure memory and HTTPS | Targeted build/tests complete; physical tests outstanding |
| 6. Distribution | HACS custom-repository metadata, manifest links and brand icon | Included for initial GitHub publication; license, security contact, privacy disclosures and Store/catalog release remain outstanding |

## Decisions

Use HA's existing HTTP server and existing remote access. No extra listener, app, daemon, container or HTTP loopback to HA. No standalone bridge is included in the published project.

Bind each config entry permanently to one updatable `todo.*` entity. The Python domain uses underscores because HA requires an importable module name; the user-facing name is `garmin-shopping-list-bridge`. Multiple entries are allowed, with one active credential each. The app supports one configured entry at a time.

Use fixed in-process `todo.get_items` and `todo.update_item` services rather than private shopping-list internals. Integration 1.0.1 requests `status: [needs_action]` for the public snapshot and excludes completed items before counting/serializing it. The limit is 100 unchecked items and 20,000 response bytes, independent of completed history. Internal POST identity/confirmation checks still inspect full history without applying watch transport limits to unrelated completed records. Match UIDs, not display names. Detect the HA service's first-match UID-or-summary ambiguity, including completed-history aliases, and refuse it rather than completing a known wrong item.

Use admin-issued high-entropy watch secrets, not broad HA OAuth/long-lived tokens. A one-time enrollment exchange is intentionally not required for this first version: explicit admin issuance plus masked settings input is simpler, and avoids another externally reachable credential-creation endpoint. Credential replacement changes Key ID and resets receipts; synchronize or explicitly discard old work first.

Use a conservative failure policy for crash-interrupted writes. Persist a reservation before mutation, verify the item after mutation, persist completion before success. On replay, a completed receipt is authoritative about the old operation, not current list status. A pending receipt with an open item returns a conflict rather than risking repeating an operation whose outcome is unknown.

Keep cache and queue separate. Persist local intent before displaying its checkbox and mark attempted before sending. Invalidate callbacks after configuration or foreground changes. A complete unchecked-set GET precedes replay, and every successful POST is followed by another GET. A missing never-attempted item is resolved as completed/deleted, but an attempted item always retrieves its receipt with its original ID, even when absent from the snapshot. Never retry a completion using a new operation ID. The existing watch PRG supports this response without a binary or credential change.

## API v1

Prefix: `/api/garmin_shopping_list_bridge/v1`. Both routes require exactly one `X-Garmin-Key-Id` header and one `X-Garmin-Key` header. Query parameters are rejected. All integration-generated responses are small JSON with `Cache-Control: no-store`.

### Read

`GET /items` returns HTTP 200:

```json
{
  "api_version": 1,
  "binding_id": "example-binding",
  "title": "Groceries",
  "items": [
    {"uid": "example-uid", "summary": "Milk", "status": "needs_action"}
  ]
}
```

Only `needs_action` entries are returned. Completed items remain in HA and are used internally when necessary, but are never included in the watch snapshot. No unavailable/malformed/oversized open-item response is converted into an empty or partial list.

### Complete

`POST /complete`, `Content-Type: application/json`, accepts exactly:

```json
{"binding_id":"example-binding","uid":"example-uid","operation_id":"installation-17"}
```

HTTP 200:

```json
{"operation_id":"installation-17","uid":"example-uid","result":"completed","replayed":false}
```

Identical successful replay returns `replayed: true` without changing the item. Reusing an operation ID with another UID is rejected. Unknown items are never created. Any extra field, including `entity_id`, `service`, `status` or `url`, is rejected.

### Errors

Error shape: `{"error":"stable_code"}`. Internal exceptions and provider data are not returned.

| HTTP | Meaning / client action |
| --- | --- |
| 400 | Invalid schema/JSON/query/identifier; stop, keep work |
| 401 | Missing, invalid, expired or revoked watch credential; stop |
| 404 `item_not_found` | Authenticated completion target missing after receipt lookup; remove only that pending item |
| 408 | Body read deadline; retry later |
| 409 | Binding/operation/ambiguity/uncertain-outcome conflict; manual review |
| 413 | Body, list, field or wire response size limit; reduce data/fix request |
| 415 | Non-JSON or unsupported content encoding; fix client |
| 429 | Rate limit, `Retry-After: 60`; back off |
| 503 | List/provider/storage unavailable; preserve work; storage failure may require reload |
| 507 | Receipt capacity full; stop before mutation, replace credential after reviewing work |

Home Assistant's server/middleware/proxy may generate its own errors outside these handlers. In particular, a proxy's unrecognized 404 must not be treated as an authenticated missing-item result.

## Verification Record

Tested locally with Python 3.11.4 for 32 contract tests, 7 helper tests and 4 packaging tests, Python 3.13.3 / Home Assistant 2025.1.0 for 13 real HA API tests, and Garmin Connect IQ SDK 9.3.1 (`connectiq-sdk-mac-9.3.1-2026-12-07-7ab200325`) for targeted `fr965` compilation and 26 simulator tests. The earlier generic/`fr970` checks were superseded by successful `fr965` verification after the user installed its official device profile. These are development results, not a claim about a physical 965 or the operator's HA installation.

`garmin/bin/ShoppingList.prg` is the targeted unprovisioned binary; it contains no watch credential. The original limited 20-second simulator launch check produced no error output, but did not inspect the screen and missed layout defects. User screenshots subsequently confirmed both the original clipping and its initial fix. The requested full-screen list is now built, with a separate `ShoppingList-preview.prg` loaded for visual review using fake data. `garmin/tests/fr965-results.log` records the successful test run. Dynamic-container compiler type-inference warnings remain.

The real-HA suite covers auth registry and admin flows, real HTTP view registration/wrapping, list services, persistent reload, actual storage write failure, revocation and schema boundaries. Some integration discovery/frontend/user-injection scaffolding is substituted. Full Home Assistant bootstrap and current/newer HA versions remain to be tested.

The watch tests exercise queue durability, storage failures, receipt-aware replay, completed/missing reconciliation, old work, stale callbacks, HTTP stops, POST backoff, failed queue-removal persistence, UID selection, polling timing and JSON/header handling. Six additional tests measure real simulator fonts and assert circle-safe text/checkbox bounds, no text overlap, word wrapping, five-row scrolling, detail paging and START completion. They do not measure rendering or transport on physical hardware.

The original fixed-position UI used 25-pixel line spacing with a 37-pixel font and assumed full rectangular width at the bottom of the round screen. User screenshots revealed clipped/overwritten glyphs. Layout now uses font metrics and the narrowest circle chord across each text box. Per the user's activity-picker reference, the populated shopping screen is a five-row, single-line list without persistent headers or status bars; full details are in the menu. A separate permission-free preview app provides fake products for visual/interaction review without real credentials or writes.

## Remaining Acceptance Checks

- Targeted `fr965` app/test build and simulator tests are complete; repeat them after future code changes.
- Use a private test credential on a physical 965; verify layout, controls, long Unicode names, 20/50/100-item memory usage and storage failures.
- Verify chosen Nabu Casa/proxy/VPN HTTPS path through Garmin Connect over cellular with the phone locked.
- Exercise offline restart, deleted items, concurrent reopen, lost POST reply, HA restart and manual recovery of uncertain operations.
- Confirm settings delivery through a private/beta Store install if choosing that distribution method instead of a private provisioned PRG.
- Record actual HA version, watch firmware, phone OS, SDK version, response latency and memory results before treating the app as daily-use ready.
