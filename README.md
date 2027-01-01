![Hass Shopping List: your Home Assistant shopping list, on your wrist](docs/hero.png)

# Hass Shopping List

See your Home Assistant shopping list on a compatible Garmin watch and check off items with its select button. If you lose your connection, the watch saves your changes and syncs them when it reconnects with the app open.

> [!NOTE]
> This project was entirely vibe-coded with AI assistance. Start with a disposable list before relying on it for everyday shopping.

## Install

You'll need a [supported Garmin watch](garmin/README.md#supported-watches) paired with Garmin Connect, Home Assistant **2025.1 or later**, an editable `todo.*` list, and an HTTPS Home Assistant URL your phone can reach.

1. Install **Hass Shopping List** from the Connect IQ Store. New models are available there only after Garmin publishes the update. For USB testing, see the [watch setup guide](garmin/README.md).
2. [Open the bridge in Home Assistant Marketplace or HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=lud-hu&repository=hass-shopping-list-to-garmin-connect&category=integration). Connect GitHub and add it as a custom repository if prompted. Alternatively, add [this repository](https://github.com/lud-hu/hass-shopping-list-to-garmin-connect) as an **Integration** from the store menu.
3. Download **garmin-shopping-list-bridge** using the latest stable release, then restart Home Assistant. For manual installation, extract the [release ZIP](https://github.com/lud-hu/hass-shopping-list-to-garmin-connect/releases/latest) and copy its `garmin_shopping_list_bridge` directory into your Home Assistant `custom_components/` directory.
4. In **Settings > Devices & services > Add integration**, select **garmin-shopping-list-bridge** and choose your to-do list. Open **Configure > Issue or replace credential**. Store the displayed values securely and confirm to activate the credential.
5. In the watch app's phone settings, enter your HTTPS origin (`baseUrl`, without `/api`), Key ID (`keyId`), watch secret (`watchKey`), and Binding ID (`bindingId`). Use the integration-issued secret, not a Home Assistant access token.

Marketplace is under **Settings > Marketplace** on Home Assistant 2026.11 and newer. On older versions, use HACS. Only the bridge is installed on Home Assistant; the two stores distribute separate components.

## Use The Watch App

- **UP / DOWN**: Highlight an item. **START / SELECT**: Check it off. A yellow check means it's saved on the watch but not yet confirmed by Home Assistant.
- **Hold UP**: Open the menu for refresh, sync status, and recovery. If sync has stopped, fix the cause and choose **Retry stopped sync**.
- The watch shows unchecked items only, up to 100 and subject to a 20 KB response limit. Add or edit items in Home Assistant. The watch does not sync in the background.
- Finish pending changes before switching lists, rotating credentials, or uninstalling. A new list requires a new integration entry. For a lost or compromised watch, revoke its credential immediately.

Test a completion on a disposable list over the same connection you'll use while shopping, including cellular if needed. Use a trusted HTTPS endpoint such as your existing Home Assistant Cloud URL. Don't expose plain HTTP directly to the internet or share your watch credential.

## More Information

- [Watch setup, simulator, and build instructions](garmin/README.md)
- [Bridge API and troubleshooting details](docs/API.md) and [security model](SECURITY.md)
- [Privacy policy](PRIVACY.md), [changelog](CHANGELOG.md), and [MIT license](LICENSE)

This project is not affiliated with or endorsed by Garmin or Home Assistant.
