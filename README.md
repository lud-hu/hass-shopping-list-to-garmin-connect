# Hass Shopping List

A Connect IQ shopping-list app for the Garmin Forerunner 965, backed by the **garmin-shopping-list-bridge Home Assistant custom integration**. Read one existing to-do list and complete items from the watch, with a persistent offline queue. Project-owned source is [MIT licensed](LICENSE).

```text
Watch app -> Garmin Connect on phone -> existing HTTPS Home Assistant URL
          -> garmin-shopping-list-bridge custom integration -> one to-do entity
```

No standalone bridge, container, extra listener, phone companion app, or general Home Assistant access token is required. The integration's display name is `garmin-shopping-list-bridge`; its Python domain is `garmin_shopping_list_bridge`.

## Current Status

Version **1.0.0**, the first public release, is prepared for release testing and Store submission, not yet published to the Garmin Store.

| Check | Result |
| --- | --- |
| Backend contract/security tests | 32 passed |
| Tests using real Home Assistant 2025.1 APIs, auth, entity services and disk storage | 13 passed |
| Garmin SDK 9.3.1 generic app and test compilation | Passed |
| Targeted `fr965` app and test compilation, SDK 9.3.1 | Passed |
| Garmin sync and layout tests in official `fr965` simulator | 27 passed |
| HTTPS setup-helper tests | 7 passed |
| Repository packaging and credential-free defaults tests | 5 passed |
| Release-builder safety tests | 33 passed |
| Device/network validation | Test your installation; Store settings and migration need separate validation |

**Release artifacts:** the public build produces `dist/HassShoppingList-1.0.0.iq` for Store upload, `dist/HassShoppingList-fr965-1.0.0.prg` for credential-free USB testing, a runtime-only HA ZIP and checksums. Artifacts are generated locally, not committed. Build instructions are below. The regular developer build remains `garmin/bin/ShoppingList.prg`; private USB provisioning is described below. An unprovisioned binary cannot sync until configured.

## Features

- One immutable to-do entity per integration entry, with one active watch credential per entry.
- Send and display unchecked items only; completed history stays in Home Assistant.
- Complete existing items by UID, including when names are duplicated.
- Cache, durable pending operations, foreground refresh, backoff and manual refresh.
- Durable server operation receipts prevent successful retries from completing a subsequently reopened item again.
- Full-screen scrolling list, START-button checkboxes and compact sync/error indicators, with sync status and recovery actions in the menu.
- Administrator-only credential issuance/replacement/revocation, with 365-day expiry.

There is no adding, deleting, renaming, reopening, touch UI, background sync, or automatic discovery. Closing the watch app stops synchronization. Home Assistant is the source of truth.

## Requirements

- Home Assistant **2025.1 or later**. The tested reference is 2025.1.0; newer releases still need validation on your installation.
- An existing `todo.*` entity supporting `UPDATE_TODO_ITEM`, such as Shopping list or Local to-do. Start with a disposable test list.
- An HTTPS Home Assistant origin reachable by Garmin Connect, with a trusted, valid certificate.
- A Forerunner 965 paired with Garmin Connect on a phone.
- Garmin Connect IQ SDK, the **Forerunner 965 (`fr965`) device profile**, Java supported by the SDK, and a private developer signing key.

## Choose Home Assistant Access

The recommended combination is **a narrowly scoped integration credential plus your existing Nabu Casa HTTPS remote URL**, if you already use Home Assistant Cloud. This avoids opening a new router port or operating another server. The custom routes and headers still need an end-to-end test through your tunnel.

| Access route | Guidance |
| --- | --- |
| Home Assistant Cloud / Nabu Casa | Preferred straightforward remote route if available. Enable remote access and use the exact HTTPS remote origin shown by HA. |
| Phone VPN | Keeps HA off the public Internet. Use trusted HTTPS inside the VPN and verify Garmin Connect traffic and DNS actually traverse it. Browser connectivity alone is not proof. |
| Existing managed HTTPS reverse proxy | Suitable if you already operate it securely. Forward the two custom headers, use valid TLS, configure HA trusted proxies narrowly, and avoid browser-only login challenges on the API. |
| Local HTTPS only | Works while the phone can reach that network. It will not work at a supermarket without a suitable remote route. |

Do not expose plain HTTP port 8123 directly to the Internet, disable certificate validation, use a self-signed certificate as a presumed working transport, or add a new public bridge port. An IP address or `.local` hostname is not automatically reachable remotely. Use a final URL that does not redirect to another host; never route credentials through an untrusted proxy. The Garmin transport does not provide this app with a documented redirect-policy control.

Enable MFA for Home Assistant administrator accounts, keep HA/phone/watch software updated, and protect your HA backups. If using a proxy, redact the `X-Garmin-Key` header and request bodies from traffic/debug logs. Never put secrets into query strings.

## Install The Integration

### HACS / Marketplace

No SSH access or extra hosted service is required. On Home Assistant 2026.11 and later, open **Settings > Marketplace**; on older installations, open HACS.

1. Back up Home Assistant and prepare a disposable test to-do list.
2. Open **Custom repositories** from the store menu and add `https://github.com/lud-hu/hass-shopping-list-to-garmin-connect`, selecting **Integration** if prompted.
3. Find **garmin-shopping-list-bridge** and download/install it. Until a release is published, select the default branch (`main`).
4. Restart Home Assistant, then open **Settings > Devices & services > Add integration** and search for **garmin-shopping-list-bridge**.
5. Choose the test list, open the entry's **Configure** action, and issue a watch credential as described below.

Only the custom integration is installed by HACS/Marketplace. The watch app is built and sideloaded separately. This repository does not need to be accepted into the default catalog to be installed as a custom repository, but it must be public on GitHub. Do not enable automatic updates while testing unreviewed development changes.

### Manual Installation

1. Back up Home Assistant. Create a test to-do list and add two or three items, including duplicate names.
2. Put the **entire** `custom_components/garmin_shopping_list_bridge/` directory into your Home Assistant configuration directory under `custom_components/garmin_shopping_list_bridge/`. No standalone bridge is installed.
3. Restart Home Assistant. Sign in as an administrator.
4. Open **Settings > Devices & services > Add integration**, search for **garmin-shopping-list-bridge**, and choose the test `todo.*` entity.
5. Open the integration entry's **Configure** action. Select **Issue or replace credential**.
6. Record the displayed **Key ID**, **Secret**, **Binding ID**, and expiry in a password manager. The secret is shown once in that confirmation form. Activate it by checking the confirmation box and submitting. Cancelling leaves the previous credential unchanged.
7. Test access with the helper below, then provision the watch.

The list target is immutable. To change lists, create a new integration entry and credential; finish or explicitly discard old pending watch work before switching. Each additional watch should use its own entry, even when sharing a list, so access can be revoked independently.

The integration registers only two device routes on HA's existing HTTP server. Those routes use integration-specific authentication; all normal HA authentication remains unchanged. A normal HA bearer token alone cannot access them, and a watch credential does not authenticate to HA's general API.

## Test The Backend

From the repository root, run:

```sh
python3 scripts/check_bridge.py
```

The helper prompts for the HTTPS origin, Key ID, Binding ID and hidden secret. It uses standard certificate verification, no redirects and no environment proxy. It lists items and optionally completes one after explicit confirmation. No credential appears in command-line arguments or shell history. Use the same HTTPS URL intended for the watch. Do not paste the secret into issue reports.

Confirm that the selected UID, not another same-named item, changes in HA. Run once with a wrong secret to check access is denied. Use Configure > Revoke credential and check the previous secret stops working, including after an HA restart. Issue a new credential for the watch afterwards.

Responses are limited to **100 unchecked items**, 256 characters per summary, 128 characters per UID and **20,000 UTF-8 bytes**. Completed items are excluded before item-count and response-size checks; even a large completed history does not consume the watch's budget. Long unchecked names/UIDs can still hit the byte limit before 100 items. The open list is never silently truncated.

If the watch reported "List too large" on an early private build because of completed history, install the public HA integration and restart HA. On the watch, hold UP and choose **Retry stopped sync**, then confirm. The error stop is persistent, so ordinary Refresh or reopening the app does not clear it. Existing watch builds, credentials and pending operations remain compatible; a watch reinstall is not required for this change.

## Build And Install The Watch App

Install the SDK from [Garmin's SDK page](https://developer.garmin.com/connect-iq/sdk/), accept its developer agreement, and install **Forerunner 965** in SDK Manager's **Devices** tab. SDK Manager may require your Garmin login; enter it only in Garmin's own interface. See [garmin/README.md](garmin/README.md) for detailed build and simulator instructions.

The implementation was checked with SDK **9.3.1** and a private development signing key. Generate and securely retain your own Garmin signing key using Garmin's documented tooling. Never commit it. The SDK and keys are not distributed in this repository.

From `garmin/`, with the SDK/profile installed:

```sh
export CIQ_SDK_HOME="/absolute/path/to/connectiq-sdk"
export DEVELOPER_KEY="/absolute/path/to/developer_key.der"
sh scripts/build.sh
TEST_BUILD=1 sh scripts/build.sh
"$CIQ_SDK_HOME/bin/connectiq"
"$CIQ_SDK_HOME/bin/monkeydo" bin/ShoppingList-test.prg fr965 -t
```

The production manifest targets only `fr965` and requires API 3.2.0. All 27 tests pass on the reference `fr965` simulator. Layout tests measure real simulator fonts and check text/checkbox bounds and text overlap, and the menu test checks the app name and menu actions. Compiler dynamic-container type-inference warnings remain. Run the tests on your own SDK/device combination before distributing a modified build.

For a credential-free visual preview with fake products, see [the simulator preview instructions](garmin/README.md#visual-preview). It is a separate app with no networking permission or persistent state, not the Home Assistant client.

### Credential-Free Release Build

From the repository root, with the SDK installed and an external private signing key configured:

```sh
export CIQ_SDK_HOME="/absolute/path/to/connectiq-sdk"
export DEVELOPER_KEY="/absolute/private/path/to/developer_key.der"
PRIVATE_BUILD=0 TEST_BUILD=0 python3 scripts/build_release.py
```

The builder targets macOS/Linux with Python 3.11+ and Java 11+. It compiles a fresh production-only snapshot, rejects provisioned settings, and inspects the generated artifacts. Outputs are the `.iq`, fr965 `.prg`, runtime-only HA `.zip` and `SHA256SUMS` under `dist/`. Check them with `shasum -a 256 -c SHA256SUMS` from that directory. The IQ is the Store upload package; the PRG is for USB testing. Neither contains a configured HA credential. Nothing is published automatically.

Keep the private signing key outside the repository and protect its backup. Future updates to an existing Store app require the same app UUID and key. Before changing installation method or uninstalling, finish pending operations; sideload-to-Store data preservation is not guaranteed. Read [Garmin's publishing documentation](https://developer.garmin.com/connect-iq/articles/core-topics/Publishing_to_the_Store.html) for current submission requirements.

### Private USB Test Build

Sideloading alone does not guarantee app-settings support in Garmin's phone apps. For a first private test, use a dedicated test credential and the provisioning helper:

```sh
# Run inside garmin/.
python3 scripts/provision.py
PRIVATE_BUILD=1 sh scripts/build.sh
```

The helper prompts for all four settings and writes gitignored resources under `garmin/private/` with restrictive permissions. The resulting `garmin/private/bin/ShoppingList-private.prg` **contains the secret**. Keep this PRG and private resources out of releases, cloud-shared folders and bug reports. Revoke that credential and remove private artifacts after testing.

Older private builds wrote to `garmin/bin/ShoppingList.prg`. Treat existing files there as private until you successfully rebuild without `PRIVATE_BUILD=1`.

Connect the intended watch by USB, place the device-targeted PRG into its `GARMIN/APPS` directory, safely eject, and open **Hass Shopping List**. Verify the destination watch before transferring the credential-bearing build. Use the same app ID and signing key for updates; uninstalling can erase unsynchronized work.

### Settings-Based Installation

For a private/beta Garmin Store installation that supports phone settings, configure:

| Setting | Value |
| --- | --- |
| `baseUrl` | HTTPS origin only, e.g. `https://ha.example.org`; no `/api` path |
| `keyId` | Integration-issued Key ID |
| `watchKey` | Integration-issued secret, not an HA token |
| `bindingId` | Integration-issued Binding ID |

The app persists the credential in app-private storage, then clears the temporary `watchKey` property. A password field masks input; it is not proof of encrypted storage or erasure of phone/settings backups. Settings delivery through a beta Store installation has not been tested here.

## Controls And Sync

| Input | Action |
| --- | --- |
| UP / DOWN | Select item |
| Top-right START | Tick the selected item, persist its completion and attempt sync |
| BACK | Return / exit |
| Hold UP / MENU | Refresh, sync status, old-work confirmation, retry, discard |

A pending checkbox means **saved locally**, not yet acknowledged by HA. A fresh read of all unchecked items precedes replay, each request is serialized, and the same operation ID is retained across retries/restarts. Attempted operations still retrieve their server receipt even if absent from that open-only snapshot. A successful completion is followed by a fresh read. Cache/error states are distinct from a successfully loaded empty list.

The shopping screen uses the whole display for five aligned single-line rows, a flat selection highlight and checkboxes, without a header, counter or status footer. Long names are ellipsized; full names remain available in Home Assistant. A yellow tick is pending. A yellow `~` beside the selection means cached/stale data, and a red `!` means sync is stopped; hold UP and choose **Sync status** for the error, pending count and cache age. Missing setup and empty lists have separate screens.

The open app refreshes about every 20 seconds. Network/server failures back off at 5, 15, 30 and 60 seconds, then at most once per minute. Authentication, binding, schema, size and receipt-capacity failures stop automatic retries without deleting work. Correct the cause and use **Retry stopped sync**. Operations aged 24 hours, or affected by clock rollback, require explicit confirmation.

Changing URL, binding or Key ID with pending work pauses requests. Restore the original settings or explicitly **Discard pending queue** before switching. Discarding does not undo a completion already accepted by HA. Replacing a server credential also replaces its receipt history, so finish the old queue first when possible. For a lost/compromised watch, revoke immediately rather than waiting for sync.

There is no atomic transaction across a to-do provider's service call and bridge storage. An interrupted reserved operation that is still open returns `409 operation_uncertain`, requiring manual review rather than risking re-completion. A first delayed offline completion can still override an intentional concurrent reopen. No exactly-once or real-time background guarantee is made.

## Test Before Everyday Use

1. Complete a duplicate-named item and verify only its UID changed.
2. Disconnect the phone, queue several completions, close/reopen the app, reconnect and verify persistence and sync.
3. Change the list from HA while the app is open; confirm the next refresh sees it.
4. Turn off phone Wi-Fi and test reading and completing over cellular, with the phone locked and Garmin Connect in the background. Repeat through your VPN if applicable.
5. Revoke the credential and restart HA; verify the watch stops sending without losing its queue.
6. Test empty, 20-, 50- and 100-item lists, long Unicode names, unavailable HA, and a removed item. Record memory/performance on the actual 965.

See [docs/API.md](docs/API.md) for the integration API and error contract, and [SECURITY.md](SECURITY.md) for the security boundary and limitations.

## Developer Tests

Use a separate Python 3.13 virtual environment for the tested HA reference:

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -I custom_components/garmin_shopping_list_bridge/tests/test_api.py
.venv/bin/python -I custom_components/garmin_shopping_list_bridge/tests/test_real_ha.py
python3 -m unittest discover -s tests -v
```

The contract suite uses doubles; the real-HA suite uses actual auth, flow managers, HTTP wrappers, to-do entity services and storage, while substituting frontend registration, integration discovery and HTTP user injection. Neither is a full HA startup nor a test of your external tunnel. Garmin simulator tests require the separate SDK commands above.

## Project Layout

| Path | Purpose |
| --- | --- |
| `custom_components/garmin_shopping_list_bridge/` | Integration, administrator flows, API and backend tests |
| `garmin/` | Monkey C app, resources, state-machine tests and private build helpers |
| `scripts/check_bridge.py` | Interactive HTTPS integration check |
| `scripts/build_release.py` | Audited public IQ/PRG/HA ZIP release builder |
| `docs/API.md` | Scoped device API, limits, receipt semantics and errors |
| `PRIVACY.md`, `LICENSE`, `VERSION`, `CHANGELOG.md` | Privacy policy, MIT license and release metadata |
| `hacs.json` | Custom repository metadata for HACS / Marketplace |

All maintained documentation is English. HACS / Marketplace custom-repository metadata and an MIT license are included; default-catalog acceptance and Garmin Store submission have not been performed. Review the [privacy policy](PRIVACY.md) and complete the remaining release acceptance checks before public Store submission. This project is not affiliated with or endorsed by Garmin or Home Assistant.

## References

- [HA remote access](https://www.home-assistant.io/docs/configuration/remote/) and [HTTP/proxy configuration](https://www.home-assistant.io/integrations/http/)
- [HA authentication](https://developers.home-assistant.io/docs/auth_api/) and [custom HTTP endpoints](https://developers.home-assistant.io/docs/api/rest/#add-your-own-endpoint)
- [To-do actions](https://www.home-assistant.io/integrations/todo/) and [config flows](https://developers.home-assistant.io/docs/config_entries_config_flow_handler/)
- [Garmin HTTPS requests](https://developer.garmin.com/connect-iq/articles/core-topics/HTTPS.html), [Communications](https://developer.garmin.com/connect-iq/api-docs/Toybox/Communications.html), [Storage](https://developer.garmin.com/connect-iq/api-docs/Toybox/Application/Storage.html) and [security model](https://developer.garmin.com/connect-iq/articles/core-topics/Security.html)
- [Garmin sideload/settings FAQ](https://forums.garmin.com/developer/connect-iq/w/wiki/4/new-developer-faq)
