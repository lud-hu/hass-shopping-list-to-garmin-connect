# Changelog

## 1.0.1 - Marketplace catalog preparation

- Add Marketplace and Hassfest validation for the Home Assistant integration.
- Shorten the README, add the store artwork, and disclose AI-assisted development.
- No changes to the watch app or its protocol. The Garmin Store build does not need replacing.

## 1.0.0 - First public release

- Rename the Connect IQ app to **Hass Shopping List**, preserving its app ID and signing identity.
- Remove the Item details menu entry; retain scrollable Sync status and the recovery actions.
- Keep the aligned, full-screen shopping list and top-right START completion control.
- Add credential-free Store IQ and USB PRG release packaging, a runtime-only HA integration ZIP and checksums.
- Add an MIT license, privacy policy, public API documentation and reusable release build tooling.
- Send unchecked items only; completed history no longer consumes the 100-item or 20,000-byte watch response budget.
- Preserve full-history identity checks and completion receipt replay without changing credentials or the watch protocol.
