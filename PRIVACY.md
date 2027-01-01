# Hass Shopping List Privacy Policy

Effective date: 30 December 2026

This policy covers **Hass Shopping List**, the Connect IQ watch app, and its companion Home Assistant custom integration, **garmin-shopping-list-bridge**. The project is maintained by [lud-hu](https://github.com/lud-hu). It is not affiliated with or endorsed by Garmin or Home Assistant.

## What The App Handles

The app handles the Home Assistant HTTPS address you configure, the integration's Key ID, secret and list Binding ID, unchecked shopping-item names and IDs, synchronization status, and pending item-completion operations. It does not request access to your Garmin health, fitness, location or activity data. Its only Connect IQ permission is Communications.

The watch requests your unchecked list and sends completion requests to the Home Assistant instance you configure. Requests normally pass through Garmin Connect on your paired phone and may use device networking where supported. They use HTTPS and a narrowly scoped integration credential, not your general Home Assistant access token. Your selected network, Garmin software and any Home Assistant Cloud, reverse proxy or VPN services you use participate in that transport and are subject to their own privacy policies and security practices.

The maintainer does not operate a shopping-data server, receive these requests, collect analytics or include advertising or tracking SDKs. There is no separate maintainer-service account. Your Garmin account, Home Assistant setup and any third-party remote-access service may have their own account requirements.

## Local Storage And Retention

The watch stores your configured credential, a cached list, pending operations and operation identifiers in app-private storage. It retains them so the app can work offline and retry safely. This storage is not represented as a guaranteed encrypted or hardware-backed secret vault. The secret is initially entered through Garmin settings and cleared from the app's temporary settings property after it has been saved; this does not guarantee erasure from phone/settings backups or from a privately provisioned test binary.

The Home Assistant integration stores the selected entity and list binding, a verifier of the watch secret rather than its plaintext, credential expiry information and operation receipts. Credentials expire after 365 days. Receipts are bounded and retained until credential replacement, revocation or integration-entry removal; they prevent duplicate completion of reopened items. The shopping list itself remains managed by Home Assistant and its selected to-do provider, including completed history. This app does not automatically delete that history.

No fixed expiry is imposed on the watch's cached data because it is needed for offline use. The operator controls its retention by clearing/removing the app after handling pending work. Phone, watch, HA and operator-managed backups may retain earlier copies beyond deletion from the live installation.

## Your Choices And Removal

- Revoke watch access through the integration's Configure action in Home Assistant. This prevents subsequent authorization but cannot retract a request already being executed or remotely erase a lost watch's cached data.
- Complete or deliberately discard pending operations before changing lists or uninstalling the app. Discarding pending work does not undo a completion already accepted by HA.
- Uninstall the watch app to remove its live app storage, and remove private provisioning/build artifacts you created for USB testing.
- Remove the integration entry to remove its live credential verifier and receipt store. Manage shopping items and backups separately in HA and the relevant provider.
- After restoring an older HA backup, replace affected credentials before reconnecting watches because a backup may restore old credentials or receipt history.

## Support And Privacy Questions

For privacy requests or questions, contact the maintainer through [the project's issue tracker](https://github.com/lud-hu/hass-shopping-list-to-garmin-connect/issues). Issues and their contents are public; do not include personal shopping data, credentials, HA backups, private addresses or credential-bearing binaries. The maintainer receives only information you deliberately submit through such support channels and cannot retrieve shopping data stored solely on your watch or HA instance.

Use the repository's private vulnerability-reporting feature if enabled for security-sensitive reports, as described in [SECURITY.md](SECURITY.md). If a private channel is not available, request one without publishing sensitive details. Revoke exposed credentials immediately.

Data you enter into the app is used for your configured Home Assistant connection, not submitted to Garmin as the recipient of your shopping data. Garmin has no responsibility or liability for that data under this project's operation. Use of Garmin platforms and transport remains subject to Garmin's own terms and privacy policy.

Changes to this policy will be published at this same repository path with an updated effective date. If the published policy URL changes, the maintainer must preserve a redirect or accessible reference from the old URL.
