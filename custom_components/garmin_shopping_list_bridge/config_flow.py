"""Administrator-only immutable binding and one-time credential setup."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import secrets
import time
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.http import current_request
from homeassistant.helpers.selector import EntitySelector

from .const import CREDENTIAL_LIFETIME, DOMAIN, NAME
from .runtime import BridgeError, EntryRuntime, supports_update


async def is_admin(hass: HomeAssistant, context: dict[str, Any]) -> bool:
    """Capture HA's request user in flow context, then check the auth registry.

    HA 2025.1 does not inject user_id into config/options flow context. Never
    accept a user ID from form input or substitute the installation owner.
    """
    request = current_request.get()
    user_id = context.get("user_id")
    if request is not None:
        request_user = request.get("hass_user")
        if request_user is None or (user_id and user_id != request_user.id):
            return False
        user_id = request_user.id
        context["user_id"] = user_id
    if not isinstance(user_id, str):
        return False
    user = await hass.auth.async_get_user(user_id)
    return user is not None and user.is_active and user.is_admin


class GarminShoppingListConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create a fresh binding; the target cannot be changed in options."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        if not await is_admin(self.hass, self.context):
            return self.async_abort(reason="admin_required")
        errors = {}
        if user_input is not None:
            entity_id = user_input.get("entity_id")
            if (
                set(user_input) != {"entity_id"}
                or not isinstance(entity_id, str)
                or not supports_update(self.hass, entity_id)
            ):
                errors["base"] = "invalid_entity"
            else:
                return self.async_create_entry(
                    title=f"{NAME}: {entity_id}",
                    data={"entity_id": entity_id, "binding_id": secrets.token_hex(16)},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required("entity_id"): EntitySelector(
                        {
                            "filter": [
                                {
                                    "domain": "todo",
                                    "supported_features": [
                                        "todo.TodoListEntityFeature.UPDATE_TODO_ITEM"
                                    ],
                                }
                            ],
                            "multiple": False,
                        }
                    ),
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return GarminShoppingListOptionsFlow()


class GarminShoppingListOptionsFlow(config_entries.OptionsFlow):
    """Issue/replace one credential, or revoke it durably."""

    def __init__(self) -> None:
        self._pending: dict[str, Any] | None = None
        self._expected_revision: int | None = None
        self._runtime: EntryRuntime | None = None

    def runtime(self) -> EntryRuntime | None:
        bridge = self.hass.data.get(DOMAIN)
        if bridge is None:
            return None
        runtime = bridge.entries.get(self.config_entry.entry_id)
        return runtime if runtime is not None and runtime.active else None

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if not await is_admin(self.hass, self.context):
            return self.async_abort(reason="admin_required")
        if self.runtime() is None:
            return self.async_abort(reason="entry_unavailable")
        return self.async_show_menu(step_id="init", menu_options=["issue", "revoke"])

    async def async_step_issue(self, user_input: dict[str, Any] | None = None):
        if not await is_admin(self.hass, self.context):
            return self.async_abort(reason="admin_required")
        runtime = self.runtime()
        if runtime is None:
            return self.async_abort(reason="entry_unavailable")
        # This step is a menu action, never a secret-bearing user input form.
        self._runtime = runtime
        self._expected_revision = runtime.credential_revision
        secret = secrets.token_urlsafe(32)
        expires_at = int(time.time()) + CREDENTIAL_LIFETIME
        self._pending = {
            "key_id": secrets.token_hex(16),
            "verifier": hashlib.sha256(secret.encode("utf-8")).hexdigest(),
            "expires_at": expires_at,
        }
        # The plaintext lives only in this form result, never entry data/Store.
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
            description_placeholders={
                "key_id": self._pending["key_id"],
                "secret": secret,
                "binding_id": runtime.binding_id,
                "expires_at": datetime.fromtimestamp(
                    expires_at, timezone.utc
                ).isoformat(),
            },
        )

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None):
        if not await is_admin(self.hass, self.context):
            return self.async_abort(reason="admin_required")
        runtime = self.runtime()
        if runtime is None or runtime is not self._runtime or self._pending is None:
            return self.async_abort(reason="entry_unavailable")
        if user_input is None:
            # Do not regenerate or redisplay plaintext on refresh.
            return self.async_abort(reason="secret_already_displayed")
        if set(user_input) != {"confirm"} or user_input["confirm"] is not True:
            self._pending = None
            return self.async_abort(reason="not_confirmed")
        async with runtime.lock:
            if not await is_admin(self.hass, self.context):
                return self.async_abort(reason="admin_required")
            if self.runtime() is not runtime:
                return self.async_abort(reason="entry_unavailable")
            if runtime.credential_revision != self._expected_revision:
                return self.async_abort(reason="credential_changed")
            updated = deepcopy(runtime.data)
            updated["credential"] = self._pending
            updated["receipts"] = {}
            try:
                await runtime.save(updated)
            except BridgeError:
                return self.async_abort(reason="storage_unavailable")
            self._pending = None
            runtime.credential_revision += 1
            runtime.limiter.requests.clear()
        return self.async_create_entry(title="", data={})

    async def async_step_revoke(self, user_input: dict[str, Any] | None = None):
        if not await is_admin(self.hass, self.context):
            return self.async_abort(reason="admin_required")
        runtime = self.runtime()
        if runtime is None:
            return self.async_abort(reason="entry_unavailable")
        if user_input is not None:
            if set(user_input) != {"confirm"} or user_input["confirm"] is not True:
                return self.async_abort(reason="not_confirmed")
            if runtime is not self._runtime:
                return self.async_abort(reason="entry_unavailable")
            async with runtime.lock:
                if not await is_admin(self.hass, self.context):
                    return self.async_abort(reason="admin_required")
                if self.runtime() is not runtime:
                    return self.async_abort(reason="entry_unavailable")
                if runtime.credential_revision != self._expected_revision:
                    return self.async_abort(reason="credential_changed")
                updated = deepcopy(runtime.data)
                updated["credential"] = None
                updated["receipts"] = {}
                try:
                    await runtime.save(updated)
                except BridgeError:
                    return self.async_abort(reason="storage_unavailable")
                runtime.credential_revision += 1
            return self.async_create_entry(title="", data={})
        self._runtime = runtime
        self._expected_revision = runtime.credential_revision
        return self.async_show_form(
            step_id="revoke",
            data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
        )
