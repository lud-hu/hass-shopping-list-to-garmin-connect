# Changelog

## 1.1.0 - 2026-12-30

- Rename the Connect IQ app to **Hass Shopping List**, preserving its app ID and signing identity.
- Remove the Item details menu entry; retain scrollable Sync status and the recovery actions.
- Keep the aligned, full-screen shopping list and top-right START completion control.
- Add credential-free Store IQ and USB PRG release packaging, a runtime-only HA integration ZIP and checksums.
- Add an MIT license, privacy policy, public API documentation and reusable release build tooling.

## 1.0.1 - 2026-12-30

- Send unchecked items only; completed history no longer consumes the 100-item or 20,000-byte watch response budget.
- Preserve full-history identity checks and completion receipt replay without changing credentials or the watch protocol.

## 1.0.0 - 2026-12-30

- Initial private-test implementation of the Connect IQ app and scoped Home Assistant custom integration.
