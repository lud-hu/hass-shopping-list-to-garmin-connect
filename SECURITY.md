# Security Model

## Supported Scope

This is an initial implementation, not an independently audited security product. Test with a disposable list before relying on it. Keep Home Assistant, its custom integrations, the phone and watch updated. A custom integration executes with HA's process privileges: installing this code is itself a trust decision.

The watch receives a random, integration-specific bearer credential. It authorizes exactly two operations against one immutable server-side entity: read its unchecked items and complete an existing UID. It cannot create, delete, rename, reopen, call arbitrary services, select a different entity or authenticate to HA's ordinary API. Completed shopping items are not included in list responses. The server may inspect completed history internally to verify completion, resolve operation receipts and reject ambiguous item identifiers.

HA has no documented shopping-list-only scope for its ordinary long-lived access tokens. The watch therefore never needs one, and the integration uses in-process to-do services without an HA token. Only the two device views opt out of normal HA authentication, and both require the custom credential independently.

## Controls

- 32 random bytes of secret material from Python `secrets`; only a SHA-256 verifier is stored server-side. Verification uses standard constant-time comparison. No custom cryptographic protocol.
- Admin request identity is resolved through HA's auth registry; active administrator status is checked on issuance, activation and revocation. No caller-supplied user ID is trusted.
- Issuance is one-time display with explicit activation; credentials expire after 365 days. Replacement and revocation are persisted and invalidate old access. Concurrent stale management flows are rejected.
- TLS is mandatory in watch configuration and the test helper. The helper disallows redirects and environment proxies. The deployed HA/proxy/tunnel must protect the connection; the integration does not add TLS or change HA's listener configuration.
- Credentials stay in headers, never URL parameters. Application code does not log secrets or provider errors. All integration-generated device responses use `Cache-Control: no-store`; no wildcard CORS.
- Exact completion schemas, duplicate-key rejection, 2,048-byte request ceiling, bounded identifiers and a 10-second body read deadline. No arbitrary URL, domain, service, status or target is accepted.
- Complete open-set validation, no partial success/truncation: at most 100 unchecked items, 20,000 UTF-8 response bytes, 128-character UIDs and 256-character summaries. Completed history is excluded before these watch limits are applied. Internal completion/identity checks do not serialize the full history to the watch or apply watch payload limits to unrelated completed items. Descriptions and provider metadata are omitted.
- Bounded global pre-authentication rate limiter (600 requests/minute), and 60 authenticated requests/minute per entry. Rate state does not grow with attacker-chosen IDs. Wrong secrets do not consume a known credential's private quota.
- Per-entry serialized access, reauthentication after awaited work and fail-closed unload. No retained runtime continues to authorize a removed integration.
- Atomic HA storage with fresh read-back verification before acknowledging writes; storage failures disable the runtime. Canceled writes are drained before releasing the operation lock.
- Durable pre-mutation reservations and post-verification receipts, retained across HA restart. Same-operation replay returns the prior receipt without mutating again. Capacity is 2,000 receipts per credential; full storage rejects new operations before mutation instead of silently evicting old receipts.
- Offline queue persisted before optimistic UI changes, same operation ID on retries, attempted marker saved before send, old-work confirmation, authentication/permanent-error stops and URL/binding/key-change isolation.

## Residual Risks

Garmin app-private storage is not treated as a hardware-backed or guaranteed encrypted vault. A compromised/lost device, phone, settings backup, private provisioning resource or credential-bearing PRG may expose a credential. Revoke it immediately in HA. Password settings only mask presentation; clearing a property cannot erase an embedded secret from a private test binary. Store-signing protection does not justify trusting developer builds as secure vaults.

A bearer credential is not proof of physical device identity. Whoever possesses it can read and complete that list until revocation or expiry. List binding is not a separate secret. A compromised HA host can bypass this integration's scope altogether.

Transport requests pass through Garmin software and possibly Home Assistant Cloud or a proxy/VPN chosen by the operator. Their routing, availability, logs, certificate handling and retention are outside this repository's control. Use the final trusted origin without cross-host redirects; Garmin's request API does not expose a documented redirect restriction. Do not enable HTTP debugging that records authentication headers or plaintext payloads. Application-level limits are not a substitute for perimeter DoS protection: the fixed global bucket can itself be exhausted, and HA's HTTP stack processes requests before the integration. JSON 401 responses deliberately do not invoke HA's IP-ban failure path.

To-do services and bridge receipts are not one transaction. An interrupted reservation can require manual review (`operation_uncertain`). Locks do not serialize HA frontend/automation/provider edits; a concurrent edit between inspection and mutation is still possible. The integration rejects detected UID/summary ambiguity, but providers may have their own semantics. First-ever offline completion can overwrite a concurrent reopen. Replacing a credential deletes its receipts, so old pending operations must not be blindly carried over to a replacement credential.

Revocation prevents new authorization. It cannot undo a to-do service call already in progress or delete cached data from an unreachable/lost watch. For data removal, revoke the credential, uninstall the watch app after handling pending work, remove private build resources, and account for phone/HA backups. HA backups can restore revoked credentials or older receipt history; after restoring a backup, replace affected credentials before reconnecting watches.

## Reporting

Do not include real credentials, HA backup files, shopping data or provisioned builds in public issues. Until the repository has a configured private security contact, use the hosting platform's private vulnerability-reporting feature if enabled, or contact the maintainer privately through an existing trusted channel. Revoke exposed credentials immediately. Do not post a vulnerability containing active secrets merely because a private channel is unavailable.
