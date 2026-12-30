# Forerunner 965 Shopping List

Connect IQ device app, Monkey C, `fr965`, minimum API 3.2.0. All files for the watch are contained in this directory. The app reads one list and completes existing items only. There is no toggle, reopen, create, delete, background service, or general Home Assistant token support.

## Build

Install Garmin's Connect IQ SDK and the Forerunner 965 device profile with the SDK Manager. A compatible Java runtime, SDK signing key and device profile are required. No SDK or signing key is bundled.

From `garmin/`:

```sh
export CIQ_SDK_HOME="/absolute/path/to/connectiq-sdk"
export DEVELOPER_KEY="/absolute/path/to/developer_key.der"
sh scripts/build.sh
```

Alternatively set `MONKEYC` to the compiler executable, or put `monkeyc` on `PATH`. Output is `bin/ShoppingList.prg`. Build a simulator test executable with `TEST_BUILD=1 sh scripts/build.sh`, start the Connect IQ simulator, then run:

```sh
"$CIQ_SDK_HOME/bin/monkeydo" bin/ShoppingList-test.prg fr965 -t
```

`tests/SyncTests.mc` contains 20 tests exercising production engine logic with fake persistence and captured requests: durable-before-checkbox ordering, full-read-before-replay, receipt retrieval, open-only/completed-item reconciliation, lost-reply/reopened-item safety, the 100-open-item boundary, age confirmation, stale callbacks, authentication stops, POST backoff, failed queue-removal persistence, UID-based selection after list changes, the 20-second polling boundary, and JSON/header validation. Test credentials are fake and cannot reach any server.

`tests/LayoutTests.mc` adds six tests using the real simulator font measurements. They exercise setup, empty, long/error lists, five-row scrolling, START-button completion, word wrapping and detail scrolling, asserting that text/checkbox rectangles remain inside an inset circle and that text does not overlap. Only the selection background intentionally extends to the physical screen edge. Total: 26 tests.

## Visual Preview

The separate preview app has a different app ID, fake products, memory-only state and no networking permission. It lets you inspect the list and test UP/DOWN and top-right START without provisioning an HA credential. Do not confuse it with the real app: its ticks are not synchronized or retained after exit.

From `garmin/`, with the SDK and signing-key environment variables above:

```sh
"$CIQ_SDK_HOME/bin/monkeyc" -f preview.jungle -d fr965 -y "$DEVELOPER_KEY" -o bin/ShoppingList-preview.prg -w
"$CIQ_SDK_HOME/bin/monkeydo" bin/ShoppingList-preview.prg fr965
```

The simulator's **File > Save Screen Capture** exports the actual display for visual review. This avoids needing macOS screen-capture permission in a terminal session.

## Settings

Configure these four settings through Garmin's supported app settings workflow (a private/beta Store installation may be necessary for phone settings):

| Setting | Value |
| --- | --- |
| `baseUrl` | HTTPS origin, for example `https://ha.example.org`, optional port, no API path |
| `keyId` | Scoped watch key ID |
| `watchKey` | Scoped watch secret, entered using a password setting |
| `bindingId` | Stable ID of the list authorized by the integration |

One trailing slash is normalized away. Credentials in URLs, HTTP, paths, query strings and fragments are rejected. Hostname/port syntax is checked locally; DNS and certificate validation remain transport responsibilities. TLS certificates must be accepted by Garmin Connect/the device. Never enter an HA bearer token.

The complete credential is saved in `Application.Storage` before `watchKey` is cleared from `Application.Properties`. Other properties remain for provisioning. A blank `watchKey` reuses a saved secret only for the same URL, binding and key ID. Storage is **not a guaranteed encrypted secret store**. The app never logs settings, response bodies, headers, or secrets. Settings transfer, device storage, local build artifacts and backups still require protection.

Changing URL, binding or key ID with a nonempty queue pauses all network activity and keeps the old credentials. Restore the original settings to resume, or explicitly discard the old queue using the confirmation menu before applying new settings. Rotating the secret for the same key ID and binding is supported without losing the queue. A new key ID is treated as a switch because receipts may be scoped to the old credential.

### Private USB Sideload

USB installation alone does not guarantee phone settings support. To provision a test build without committing credentials:

```sh
python3 scripts/provision.py
PRIVATE_BUILD=1 sh scripts/build.sh
```

The helper prompts for the secret without echoing it and writes restrictive, gitignored files under `private/`. It does not modify the ordinary resources. The generated PRG **contains the provisioning secret**, even though the runtime clears its property after saving. Keep the source and build private, revoke the temporary test credential after testing, and remove private artifacts when finished. Do not publish a provisioned build. The helper does not copy files to a mounted watch or guess a device path.

For USB installation use Garmin's documented sideload workflow: place the private `.prg` in the intended device's `GARMIN/APPS` directory and safely eject. Confirm the device and path yourself to avoid copying secrets to the wrong volume. Keep the same app ID and signing key for updates; uninstalling can erase pending work and the installation operation sequence.

## Controls

| Input | Action |
| --- | --- |
| UP / DOWN | Select previous / next item |
| Top-right START | Tick and queue completion for selected UID; repeated presses do not duplicate pending work |
| BACK | Exit (or return from menu/details) |
| Hold UP / MENU | Open app menu |
| Menu: Item details | Full title; UP/DOWN scroll wrapped text |
| Menu: Sync status | Full status/error text |
| Menu: Refresh | Full read now; does not override an authentication/permanent stop |
| Menu: Confirm old operations | Explicit confirmation permits old work for the next 24 hours |
| Menu: Retry stopped sync | Explicit retry after correcting server/settings; keeps work |
| Menu: Discard pending queue | Destructive, separate confirmation; never undoes server completions |

The round 454 x 454 shopping screen is a full-screen, headerless list, similar to Garmin's activity picker: five large single-line rows, one flat selection highlight and checkboxes. Every checkbox and label shares a fixed left column based on the narrowest visible screen area; only the right-hand text limit varies with the circle. Long names have an intentional ellipsis; full text is available through **Item details**. There are no persistent title, metadata, counter or status bars. A yellow tick is pending. A yellow `~` at the selected row means cached/stale data, and a red `!` means sync is stopped. **Sync status** in the menu shows the complete message, pending count and cache age; the menu title identifies the list. Setup and empty states are separate, with a cached empty result explicitly identified when offline/stopped. Touch is intentionally not required or implemented.

## Protocol

All requests use `X-Garmin-Key-Id` and `X-Garmin-Key`, never `Authorization`. The two fixed endpoints are:

```text
GET  /api/garmin_shopping_list_bridge/v1/items
POST /api/garmin_shopping_list_bridge/v1/complete
```

POST parameters are exactly `{binding_id, uid, operation_id}`. `Communications.makeWebRequest` receives a Dictionary, JSON content-type constant, and JSON response type. There is no API 6.0.3 `:body` dependency. Integration 1.0.1+ sends unchecked items only; the existing watch parser also accepts older responses containing completed items. Reads validate API version, binding, title, UID uniqueness, statuses, item count (100 unchecked items) and compact payload budget (20 KB). Responses are accepted whole or rejected, never truncated into a partial shopping list. The API 3.2 JSON callback does not expose the original raw body length: the server must enforce its 20,000-byte wire limit, including whitespace and unnecessary escapes. A conservative compact-size estimate may reject a response very close to the limit. Transport out-of-memory/oversize errors produce a visible permanent stop.

## Persistence And Sync

`ShoppingApp.mc` owns lifecycle/settings. `SyncEngine.mc` owns persistence, credential isolation, HTTP validation, queue reconciliation and the foreground state machine. `ShoppingView.mc` owns the round-screen UI, button delegates, menu confirmations and scrollable details. `BridgeReply` captures the generation for each callback; configuration changes and view suspension invalidate old callbacks and cancel transport requests.

Independent `Application.Storage` records:

| Key | Purpose |
| --- | --- |
| `credentials.v1` | URL/binding/key ID plus the secret |
| `queue.v1` | Version, URL/binding identity, operations and persisted permanent-error stop |
| `cache.v1` | Independent confirmed open-item snapshot and successful-read timestamp |
| `sequence.v1` | Persistent installation prefix (timestamp plus random values) and monotonic counter |

Each operation stores `uid`, `operation_id`, `createdAt`, `attempted` and `approvedAt`. The sequence is saved before using an ID; the queue is saved before showing an optimistic checkbox. Storage failure stops all requests. Cache writes cannot overwrite pending work. Queue removal is saved before proceeding. No reset of the cache resets the operation sequence. A corrupted queue/credential record fails closed without deleting persisted data; export/diagnose or explicitly accept losing local work before reinstalling. The app relies on Storage's documented successful-write semantics, not an unavailable filesystem `fsync` API.

On opening, cached state is immediately available and a complete fresh read of the unchecked set precedes any POST. A never-attempted operation is durably removed when absent from that snapshot (completed or deleted). An **attempted** operation is always sent with its original ID, even when absent from the open-only snapshot, so the server can retrieve its durable receipt. This matters when an earlier completion succeeded, its reply was lost, and somebody later reopened the item. The receipt confirms the earlier operation, not the current item state; every receipt is followed by a fresh open-set read. An authenticated POST 404 with `error: item_not_found` is treated as missing after server receipt lookup and removes only that queued operation. An unrecognized/proxy 404 stops without discarding work. Names are never used as identity.

An attempted marker is persisted before transmission, closing the crash window between network send and local marking. There is one foreground request at a time; delayed callbacks from older generations are ignored. Closing the app/menu stops its timer; reopening begins with a fresh read. HTTP cancellation cannot retract a request already accepted by the server, so server receipt lookup and serialized writes are still essential.

Work aged 24 hours or more blocks replay until explicit confirmation. Clock rollback also requires confirmation. Confirmation is saved without changing the operation ID or original creation timestamp. Pending work is not silently discarded. Concurrent intentional reopen versus a first-ever completion remains a server-side conflict limitation; the UI confirmation warns about it.

Normal foreground refresh is every 20 seconds. Transient errors use 5, 15, 30 and 60 seconds, then at most once per minute, with a new full read before replay. A successful pre-replay GET does not reset a failing POST's backoff. HTTP 401/403, 400/409/413/507 and other permanent client errors stop automatically and retain work; stops survive restart. Explicit retry or corrected credentials may resume. There is no background polling or promise of sync while closed.

## Verification Status

Verified on 2026-12-29 using the official Connect IQ SDK **9.3.1**, distribution `connectiq-sdk-mac-9.3.1-2026-12-07-7ab200325`, OpenJDK 23.0.2, and a temporary RSA signing key in PKCS#8 DER format. The tested SDK was extracted into a temporary directory and selected explicitly through `CIQ_SDK_HOME`; these results do not depend on whichever SDK the SDK Manager marks as current.

After the official Forerunner 965 profile was installed through SDK Manager, both **`fr965`-targeted** builds completed with `BUILD SUCCESSFUL`. The latest official simulator run of `bin/ShoppingList-test.prg` on **`fr965`** passed **26 tests, 0 failed, 0 errors**, recorded in `tests/fr965-results.log`. This includes open-only snapshot/replay compatibility and the six rendering/interaction regression tests added after a user screenshot exposed font overlap and circular-edge clipping. The build retains dynamic-container type-inference warnings; the settings property references and 65 x 65 launcher icon no longer produce resource warnings. The shell wrapper passed `sh -n`, and the manifest/resources passed XML well-formedness checks.

Updating HA from integration 1.0.0 to 1.0.1 does not require replacing the watch PRG or credentials. After updating and restarting HA, clear a previous size-error halt with **Retry stopped sync** in the watch menu, not ordinary Refresh. Pending operations and receipt IDs must be retained.

Reproduce the targeted verification from `garmin/`, with `CIQ_SDK_HOME` pointing specifically to SDK 9.3.1 and `DEVELOPER_KEY` pointing to a private PKCS#8 DER signing key:

```sh
"$CIQ_SDK_HOME/bin/monkeyc" --version
PRIVATE_BUILD=0 TEST_BUILD=0 sh scripts/build.sh
PRIVATE_BUILD=0 TEST_BUILD=1 sh scripts/build.sh
"$CIQ_SDK_HOME/bin/connectiq"
"$CIQ_SDK_HOME/bin/monkeydo" bin/ShoppingList-test.prg fr965 -t
"$CIQ_SDK_HOME/bin/monkeydo" bin/ShoppingList.prg fr965
```

The gitignored targeted artifacts are `bin/ShoppingList.prg`, `bin/ShoppingList-test.prg`, `bin/fr965-build.log`, `bin/fr965-test-build.log`, and `bin/fr965-app-launch.log`. The ordinary app was built with `PRIVATE_BUILD=0` from the default resources, whose four provisioning properties are empty: **the binary contains no provisioned watch credential**. The signing key remains private outside the repository. To prepare a credential-bearing private test build, follow Private USB Sideload above and retain the same signing key for updates.

The private USB provisioning helper was also executed with clearly fake settings (`https://example.invalid` and fake key/binding/secret values), and `PRIVATE_BUILD=1 TEST_BUILD=0 sh scripts/build.sh` compiled successfully for `fr965` with SDK 9.3.1; the fake values were confirmed in the compiled PRG, the generated fake private inputs were removed, and the ordinary unprovisioned PRG was rebuilt with all four defaults verified empty. No real credential or USB transfer was tested.

The original launch smoke check did not inspect the screen and missed clipping defects. A subsequent user screenshot exposed those defects, and a second screenshot confirmed the metric-based clipping fix. The shopping screen was then simplified to the requested full-screen activity-picker style. Automated font/bounds/interaction checks pass for that design; screenshot and physical-watch review are separate from those checks. macOS Accessibility and automated screen capture remain unavailable in this session.

Before use, test on the real 965 with a scoped test credential. Cover 20/50/100-item lists and long Unicode titles; duplicate summaries; storage-full failures; offline restart; response lost after successful POST followed by reopen; missing UID; same-binding secret rotation; blocked URL/binding/key-ID switches; 24-hour age and clock rollback; permanent HTTP errors; Garmin Connect with a locked phone over cellular/VPN; and TLS failures. Measure memory with representative near-20-KB responses. No real-device, on-device memory/performance, visual-rendering, or real mobile HTTPS transport success is claimed here.
