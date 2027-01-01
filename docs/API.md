# Device API

The `garmin-shopping-list-bridge` custom integration runs inside Home Assistant's existing HTTP server. Its Python domain is `garmin_shopping_list_bridge`. It exposes two device endpoints for one immutable, administrator-selected `todo.*` entity per integration entry. No standalone server or general Home Assistant access token is required.

## Authentication And Scope

Both endpoints require exactly one of each header:

```http
X-Garmin-Key-Id: <KEY_ID>
X-Garmin-Key: <WATCH_SECRET>
```

The administrator issues, replaces or revokes the integration-specific credential through the entry's Configure action. Credentials expire after 365 days. The binding ID identifies the list context; it is not a secret. The server stores only a verifier of the secret. A watch credential does not authenticate to HA's general API, and an HA token alone does not authenticate to these endpoints.

Use the configured HA HTTPS origin with a trusted certificate. Never include credentials in a URL or query string. Query parameters are rejected. Integration-generated responses use JSON and `Cache-Control: no-store`; errors do not disclose provider data or internal exceptions.

The credential can read unchecked items and complete an existing UID on its bound list only. Requests cannot select another entity, service, URL or status. They cannot add, delete, rename or reopen items. Changing lists requires a new integration entry and binding, not a request parameter.

## Read Unchecked Items

```http
GET /api/garmin_shopping_list_bridge/v1/items
```

HTTP 200:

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

The response contains the complete unchecked set in provider order, not a page or a silently truncated subset. Completed history stays in HA and is excluded before applying the watch's item-count and response-size limits. An unavailable or malformed provider response is an error, never a successful empty list.

The server uses the fixed `todo.get_items` action with `status: [needs_action]`. It returns only UID, summary and status, without descriptions or other provider metadata. Identity is by UID, not name; duplicate names are allowed.

## Complete An Item

```http
POST /api/garmin_shopping_list_bridge/v1/complete
Content-Type: application/json
```

The body must contain exactly:

```json
{
  "binding_id": "example-binding",
  "uid": "example-uid",
  "operation_id": "installation-17"
}
```

HTTP 200:

```json
{
  "operation_id": "installation-17",
  "uid": "example-uid",
  "result": "completed",
  "replayed": false
}
```

The server resolves the item against the fixed entity, reserves the operation durably, invokes `todo.update_item` with the fixed status `completed`, verifies the actual item status, then stores a completion receipt before acknowledging success. Internal identity and confirmation checks inspect full history without applying watch transport limits to unrelated completed records. UID/summary ambiguity and duplicate target UIDs are rejected rather than risking a wrong-item update.

An identical successful replay returns `replayed: true` without modifying the list again. Reusing an operation ID with another UID is rejected. A receipt describes the earlier operation, not the current item state: if someone reopened the item after completion, replay must not complete it again. Read the unchecked set again after a successful POST.

The HA service call and bridge storage are not one transaction. If an interrupted reservation remains uncertain and the item is open, the server returns `409 operation_uncertain` rather than repeating the mutation. Unknown/deleted items are never recreated. Concurrent HA/provider changes are not serialized by the bridge's per-entry lock, so a first delayed offline completion can still override an intentional concurrent reopen. No exactly-once guarantee is made.

## Limits

| Limit | Value |
| --- | --- |
| Unchecked items per response | 100 |
| JSON response | 20,000 UTF-8 bytes |
| Item UID | 128 characters |
| Item summary and list title | 256 characters |
| Operation ID | 128 characters |
| Completion request body | 2,048 bytes |
| Completion body read deadline | 10 seconds |
| Authenticated requests per entry | 60 per minute |
| Shared pre-authentication request limit | 600 per minute |
| Receipts per credential | 2,000 |

Long names/IDs can hit the byte limit before 100 items. Completed history does not consume that watch budget. Duplicate JSON keys, extra fields and non-JSON or unsupported encoded bodies are rejected.

Rate-limit state is bounded. Receipts persist across HA restarts and are not silently evicted when full; new operations fail before mutation. Replacing or revoking a credential clears its receipts, so finish or explicitly discard old pending client work before a planned replacement. Revoke immediately if a credential is compromised. See [the security model](../SECURITY.md) for storage, transport and backup limitations.

## Errors

Error shape: `{"error":"stable_code"}`.

| HTTP | Meaning and client behavior |
| --- | --- |
| 400 | Invalid schema, JSON, query or identifier; stop and keep pending work |
| 401 | Missing, invalid, expired or revoked watch credential; stop automatic retries |
| 404 `item_not_found` | Item is missing after receipt lookup; do not recreate it |
| 408 | Request-body deadline; retry later |
| 409 | Binding/operation conflict, ambiguous identifier, uncertain outcome or unverified completion; review manually |
| 413 | Request, open list, field or wire-response limit; reduce data or fix the request |
| 415 | Non-JSON or unsupported content encoding; fix the client |
| 429 | Rate limit, with `Retry-After: 60`; back off |
| 503 | List, provider or storage unavailable; retain work; storage failure may require reload |
| 507 | Receipt capacity full; review work before replacing the credential |

HA middleware and external proxies can produce their own errors outside these handlers. In particular, a proxy's unstructured 404 must not be interpreted as the authenticated `item_not_found` response.

## Offline Client Behavior

Persist each local completion intent before showing its checkbox. Use a unique operation ID, mark an operation as attempted durably before sending, and keep that ID across retries and restarts. Fetch the complete unchecked set before replay. A never-attempted item absent from the snapshot is already completed or deleted and needs no mutation. An attempted item must still POST its original operation ID for receipt lookup, even when absent from the snapshot.

Retain pending work on network and server errors. Stop automatic retries on authentication or permanent client errors, and never replay a queue against a different URL, binding or credential identity. The watch requires confirmation for work aged 24 hours or affected by clock rollback. Its saved error halt is cleared through **Retry stopped sync**, not ordinary Refresh. See [the README](../README.md#controls-and-sync) for the watch controls and setup.
