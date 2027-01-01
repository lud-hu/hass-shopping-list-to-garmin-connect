# Hass Shopping List for Garmin Watches

Connect IQ watch app written in Monkey C (minimum API 3.2.0). The app reads one list and completes existing items only. There is no toggle, reopen, create, delete, background service, or general Home Assistant token support.

## Supported Watches

| Round display | Garmin models in the 1.1.0 package |
| --- | --- |
| 390 x 390 | Forerunner 70, 170, 170 Music, and 570 (42 mm); Instinct 3 AMOLED (45 mm); Instinct Crossover AMOLED |
| 416 x 416 | fenix E, fenix 8 (43 mm), fenix 9 (43 mm), and fenix 9 Pro (43 mm); Instinct 3 AMOLED (50 mm) |
| 454 x 454 | Forerunner 570 (47 mm), 965, and 970; fenix 8 (47/51 mm), fenix 8 Pro (47/51 mm and MicroLED), fenix 9 (47/51 mm), fenix 9 Pro (47 mm), tactix 8 AMOLED (47/51 mm), quatix 8 and 8 Pro (47/51 mm), D2 Mach 2 Pro, and MARQ (Gen 3) |
| 466 x 466 | fenix 9 Pro (51 mm) |

Some models share a [Garmin SDK device profile](manifest.xml). Solar/MIP and touch-first models are not included. Garmin's listing determines what you can install from the Store; GitHub builds may be ahead of it.

## Build

Install Garmin's Connect IQ SDK and the matching device profile with SDK Manager. A compatible Java runtime and signing key are required. A public release requires all profiles in the manifest.

From `garmin/`:

```sh
export CIQ_SDK_HOME="/absolute/path/to/connectiq-sdk"
export DEVELOPER_KEY="/absolute/path/to/developer_key.der"
sh scripts/build.sh
# To target another device:
CIQ_DEVICE=fr970 sh scripts/build.sh
```

Alternatively set `MONKEYC` to the compiler executable, or put `monkeyc` on `PATH`. Output is `bin/ShoppingList.prg`, overwritten on each build. `CIQ_DEVICE` defaults to `fr965`. Build a simulator test executable with `CIQ_DEVICE=fr970 TEST_BUILD=1 sh scripts/build.sh`, start the Connect IQ simulator, then run it against the same target:

```sh
"$CIQ_SDK_HOME/bin/monkeydo" bin/ShoppingList-test.prg fr970 -t
```

`tests/SyncTests.mc` contains 22 tests exercising production engine logic with fake persistence and captured requests: durable-before-checkbox ordering, full-read-before-replay, receipt retrieval, open-only/completed-item reconciliation, lost-reply/reopened-item safety, the 100-open-item boundary, age confirmation, stale callbacks, authentication stops, POST backoff, failed queue-removal persistence, UID-based selection after list changes, the 20-second polling boundary, and JSON/header validation. Test credentials are fake and cannot reach any server.

`tests/LayoutTests.mc` adds seven tests using the selected simulator profile's display dimensions and fonts. They exercise setup, empty and long/error lists, scrolling, select-button completion, word wrapping, status scrolling, the app name and the five-action menu. Text and checkboxes must fit within the inset circle without overlap. Only the selection background extends to the screen edge. Total: 29 tests.

## Public Release

From the repository root, run `PRIVATE_BUILD=0 TEST_BUILD=0 python3 scripts/build_release.py` with `CIQ_SDK_HOME` and an external `DEVELOPER_KEY` configured. The macOS/Linux builder requires Python 3.11+ and Java 11+. It produces a credential-free multi-device `dist/HassShoppingList-<version>.iq`, a reference `fr965` USB PRG, a runtime-only HA ZIP and checksums. Only the IQ is for Store uploads. Verify checksums with `shasum -a 256 -c SHA256SUMS` from `dist/`. Nothing is published automatically.

Keep the production app ID and private signing key stable for updates. Back up the key securely outside the repository. Review the [privacy policy](../PRIVACY.md), [security model](../SECURITY.md) and [Garmin publishing documentation](https://developer.garmin.com/connect-iq/articles/core-topics/Publishing_to_the_Store.html) before distribution. Complete pending sync work before switching installation methods; do not assume sideload-to-Store migration preserves app data.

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

For USB installation use Garmin's documented sideload workflow: place `private/bin/ShoppingList-private.prg` in the intended device's `GARMIN/APPS` directory and safely eject. Confirm the device and path yourself to avoid copying secrets to the wrong volume. Keep the same app ID and signing key for updates; uninstalling can erase pending work and the installation operation sequence.

## Controls

| Input | Action |
| --- | --- |
| UP / DOWN | Select previous / next item |
| START / SELECT | Tick and queue completion for selected UID; repeated presses do not duplicate pending work |
| BACK | Exit (or return from menu/status) |
| Hold UP / MENU | Open app menu |
| Menu: Sync status | Full status/error text |
| Menu: Refresh | Full read now; does not override an authentication/permanent stop |
| Menu: Confirm old operations | Explicit confirmation permits old work for the next 24 hours |
| Menu: Retry stopped sync | Explicit retry after correcting server/settings; keeps work |
| Menu: Discard pending queue | Destructive, separate confirmation; never undoes server completions |

The round shopping screen is a full-screen, headerless list. The number of rows and how much text fits depend on the display dimensions and fonts. Checkboxes and labels share a left column; long names are shortened with an ellipsis. A yellow tick is pending, a yellow `~` means cached/stale data, and a red `!` means sync has stopped. **Sync status** in the menu shows the full message, pending count and cache age. Touch is not required or implemented.

## Protocol

All requests use `X-Garmin-Key-Id` and `X-Garmin-Key`, never `Authorization`. The two fixed endpoints are:

```text
GET  /api/garmin_shopping_list_bridge/v1/items
POST /api/garmin_shopping_list_bridge/v1/complete
```

POST parameters are exactly `{binding_id, uid, operation_id}`. `Communications.makeWebRequest` receives a Dictionary, JSON content-type constant, and JSON response type. There is no API 6.0.3 `:body` dependency. The public integration sends unchecked items only; the watch parser also accepts responses from early private builds containing completed items. Reads validate API version, binding, title, UID uniqueness, statuses, item count (100 unchecked items) and compact payload budget (20 KB). Responses are accepted whole or rejected, never truncated into a partial shopping list. The API 3.2 JSON callback does not expose the original raw body length: the server must enforce its 20,000-byte wire limit, including whitespace and unnecessary escapes. A conservative compact-size estimate may reject a response very close to the limit. Transport out-of-memory/oversize errors produce a visible permanent stop.

## Persistence And Sync

`ShoppingApp.mc` owns lifecycle/settings. `SyncEngine.mc` owns persistence, credential isolation, HTTP validation, queue reconciliation and the foreground state machine. `ShoppingView.mc` owns the round-screen UI, button delegates, menu confirmations and scrollable sync status. `BridgeReply` captures the generation for each callback; configuration changes and view suspension invalidate old callbacks and cancel transport requests.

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

Reference toolchain: official Connect IQ SDK **9.3.1** and OpenJDK 23.0.2. Select your SDK explicitly through `CIQ_SDK_HOME` and use your own private PKCS#8 DER signing key.

All 29 simulator tests passed on each of the 21 supported SDK profiles for 1.1.0. Release inspection verifies all 23 hardware variants in the signed IQ and checks that provisioning defaults are empty. Simulator tests do not certify real watch firmware, phone networking or Store settings delivery.

Updating HA from an early private integration build to the public release does not require replacing the watch PRG or credentials. After updating and restarting HA, clear a previous size-error halt caused by completed history with **Retry stopped sync** in the watch menu, not ordinary Refresh. Pending operations and receipt IDs must be retained.

Reproduce the targeted verification from `garmin/`, with `CIQ_SDK_HOME` pointing specifically to SDK 9.3.1 and `DEVELOPER_KEY` pointing to a private PKCS#8 DER signing key:

```sh
"$CIQ_SDK_HOME/bin/monkeyc" --version
PRIVATE_BUILD=0 TEST_BUILD=0 sh scripts/build.sh
PRIVATE_BUILD=0 TEST_BUILD=1 sh scripts/build.sh
"$CIQ_SDK_HOME/bin/connectiq"
"$CIQ_SDK_HOME/bin/monkeydo" bin/ShoppingList-test.prg fr965 -t
"$CIQ_SDK_HOME/bin/monkeydo" bin/ShoppingList.prg fr965
```

Build outputs under `bin/` and `dist/` are gitignored. Ordinary and release builds use the empty default settings; private USB builds include the credential you enter. Do not distribute a private build. Keep credentials and signing keys out of logs, issue reports and version control.

Before use, test on your own watch with a scoped test credential. Cover a long list, duplicate summaries, offline restart, settings delivery, and Garmin Connect with a locked phone over cellular/VPN. Measure memory with representative near-20-KB responses before claiming support on a new hardware profile.
