"""Real HA API tests, run separately with Python 3.13 and HA 2025.1.0.

Run with: python -I tests/home_assistant/test_real_ha.py
Only frontend registration, integration discovery and HTTP user injection are
stubbed. Entity services, flow managers, auth registry, HTTP views and Store are real.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
import hashlib
import importlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from homeassistant import config_entries, data_entry_flow, loader
from homeassistant.auth import auth_manager_from_config
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.components import todo
from homeassistant.components.config.config_entries import (
    ConfigManagerFlowIndexView,
    ConfigManagerFlowResourceView,
    OptionManagerFlowIndexView,
    OptionManagerFlowResourceView,
)
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import device_registry, entity_registry
from homeassistant.helpers.http import current_request
from homeassistant.helpers.storage import Store
from homeassistant.util.file import WriteError

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
integration = importlib.import_module("custom_components.garmin_shopping_list_bridge")
api = importlib.import_module(f"{integration.__name__}.api")
flows = importlib.import_module(f"{integration.__name__}.config_flow")
runtime_module = importlib.import_module(f"{integration.__name__}.runtime")
DOMAIN = "garmin_shopping_list_bridge"
PREFIX = f"/api/{DOMAIN}/v1"


class TestList(todo.TodoListEntity):
    _attr_name = "Groceries"
    _attr_should_poll = False
    _attr_supported_features = todo.TodoListEntityFeature.UPDATE_TODO_ITEM

    def __init__(self):
        self.entity_id = "todo.test"
        self.updates = []
        self._attr_todo_items = [
            todo.TodoItem(
                uid="uid-1", summary="Milk", status=todo.TodoItemStatus.NEEDS_ACTION
            ),
            todo.TodoItem(
                uid="uid-2", summary="Eggs", status=todo.TodoItemStatus.COMPLETED
            ),
        ]

    async def async_update_todo_item(self, item):
        self.updates.append(item.uid)
        self._attr_todo_items = [
            item if old.uid == item.uid else old for old in self.todo_items
        ]
        self.async_write_ha_state()


class RealHaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.hass = HomeAssistant(self.directory.name)
        self.addAsyncCleanup(self.hass.async_stop)
        loader.async_setup(self.hass)
        self.hass.config_entries = config_entries.ConfigEntries(self.hass, {})
        await device_registry.async_load(self.hass)
        await entity_registry.async_load(self.hass)
        self.hass.auth = await auth_manager_from_config(self.hass, [], [])
        self.admin = await self.hass.auth.async_create_user(
            "Admin", group_ids=[GROUP_ID_ADMIN]
        )
        self.user = await self.hass.auth.async_create_user(
            "User", group_ids=[GROUP_ID_USER]
        )
        with patch.object(todo.frontend, "async_register_built_in_panel"):
            await todo.async_setup(self.hass, {})
        self.entity = TestList()
        await self.hass.data[todo.DATA_COMPONENT].async_add_entities([self.entity])
        self.entry = config_entries.ConfigEntry(
            version=1,
            minor_version=1,
            domain=DOMAIN,
            title="Test",
            data={"entity_id": "todo.test", "binding_id": "b" * 32},
            options={},
            source="user",
            unique_id=None,
            discovery_keys={},
        )
        self.hass.config_entries._entries[self.entry.entry_id] = self.entry
        self.hass.data[DOMAIN] = runtime_module.BridgeRuntime()
        await integration.async_setup_entry(self.hass, self.entry)
        self.runtime = self.hass.data[DOMAIN].entries[self.entry.entry_id]
        data = deepcopy(self.runtime.data)
        data["credential"] = {
            "key_id": "key-id",
            "verifier": hashlib.sha256(b"watch-secret").hexdigest(),
            "expires_at": 9999999999,
        }
        await self.runtime.save(data)
        self.headers = {"X-Garmin-Key-Id": "key-id", "X-Garmin-Key": "watch-secret"}
        self.body = {"binding_id": "b" * 32, "uid": "uid-1", "operation_id": "op-1"}
        handler = patch.object(
            config_entries,
            "_async_get_flow_handler",
            return_value=flows.GarminShoppingListConfigFlow,
        )
        handler.start()
        self.addCleanup(handler.stop)

        @web.middleware
        async def auth_context(request, handler):
            if identity := request.headers.get("X-Test-User"):
                request["hass_user"] = self.admin if identity == "admin" else self.user
                request["ha_authenticated"] = True
            token = current_request.set(request)
            try:
                return await handler(request)
            finally:
                current_request.reset(token)

        app = web.Application(middlewares=[auth_context])
        for view in (
            api.ItemsView(self.hass),
            api.CompleteView(self.hass),
            ConfigManagerFlowIndexView(self.hass.config_entries.flow),
            ConfigManagerFlowResourceView(self.hass.config_entries.flow),
            OptionManagerFlowIndexView(self.hass.config_entries.options),
            OptionManagerFlowResourceView(self.hass.config_entries.options),
        ):
            view.register(self.hass, app, app.router)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def options(self):
        result = await self.client.post(
            "/api/config/config_entries/options/flow",
            headers={"X-Test-User": "admin"},
            json={"handler": self.entry.entry_id},
        )
        self.assertEqual(result.status, 200)
        return await result.json()

    async def step(self, flow_id, data):
        result = await self.client.post(
            f"/api/config/config_entries/options/flow/{flow_id}",
            headers={"X-Test-User": "admin"},
            json=data,
        )
        self.assertEqual(result.status, 200)
        return await result.json()

    async def test_real_services_exclude_completed_and_replay_survives_reload(self):
        result = await self.client.get(f"{PREFIX}/items", headers=self.headers)
        self.assertEqual(result.status, 200)
        self.assertEqual(
            [item["uid"] for item in (await result.json())["items"]], ["uid-1"]
        )
        result = await self.client.post(
            f"{PREFIX}/complete", headers=self.headers, json=self.body
        )
        self.assertEqual(result.status, 200)
        snapshot = await self.client.get(f"{PREFIX}/items", headers=self.headers)
        self.assertEqual((await snapshot.json())["items"], [])
        await integration.async_unload_entry(self.hass, self.entry)
        self.assertFalse(self.runtime.active)
        await integration.async_setup_entry(self.hass, self.entry)
        self.entity._attr_todo_items[0].status = todo.TodoItemStatus.NEEDS_ACTION
        result = await self.client.post(
            f"{PREFIX}/complete", headers=self.headers, json=self.body
        )
        self.assertTrue((await result.json())["replayed"])
        self.assertEqual(self.entity.updates, ["uid-1"])

    async def test_large_completed_history_does_not_limit_real_reads_or_writes(self):
        self.entity._attr_todo_items.extend(
            todo.TodoItem(
                uid=f"old-{index}",
                summary="x" * 1000,
                status=todo.TodoItemStatus.COMPLETED,
            )
            for index in range(1000)
        )
        result = await self.client.get(f"{PREFIX}/items", headers=self.headers)
        self.assertEqual(result.status, 200)
        self.assertEqual(len((await result.json())["items"]), 1)
        self.assertLess(len(await result.read()), 1000)
        result = await self.client.post(
            f"{PREFIX}/complete", headers=self.headers, json=self.body
        )
        self.assertEqual(result.status, 200)
        self.assertEqual(self.entity.updates, ["uid-1"])
        result = await self.client.get(f"{PREFIX}/items", headers=self.headers)
        self.assertEqual(result.status, 200)
        self.assertEqual((await result.json())["items"], [])

    async def test_completed_history_ambiguity_is_rejected_by_real_services(self):
        self.entity._attr_todo_items.insert(
            0,
            todo.TodoItem(
                uid="old-item",
                summary="uid-1",
                status=todo.TodoItemStatus.COMPLETED,
            ),
        )
        result = await self.client.get(f"{PREFIX}/items", headers=self.headers)
        self.assertEqual(len((await result.json())["items"]), 1)
        result = await self.client.post(
            f"{PREFIX}/complete", headers=self.headers, json=self.body
        )
        self.assertEqual(result.status, 409)
        self.assertEqual((await result.json())["error"], "ambiguous_item_identifier")
        self.assertEqual(self.entity.updates, [])
        self.assertEqual(self.runtime.data["receipts"], {})

    async def test_real_service_ambiguity_is_rejected_without_receipt(self):
        self.entity._attr_todo_items.insert(
            0,
            todo.TodoItem(
                uid="other",
                summary="uid-1",
                status=todo.TodoItemStatus.NEEDS_ACTION,
            ),
        )
        result = await self.client.post(
            f"{PREFIX}/complete", headers=self.headers, json=self.body
        )
        self.assertEqual(result.status, 409)
        self.assertEqual((await result.json())["error"], "ambiguous_item_identifier")
        self.assertEqual(self.entity.updates, [])
        self.assertEqual(self.runtime.data["receipts"], {})

    async def test_real_store_suppressed_failure_disables_before_mutation(self):
        with patch.object(
            Store, "_async_write_data", side_effect=WriteError("test write failure")
        ):
            with self.assertLogs("homeassistant.helpers.storage", level="ERROR"):
                result = await self.client.post(
                    f"{PREFIX}/complete", headers=self.headers, json=self.body
                )
        self.assertEqual(result.status, 503)
        self.assertFalse(self.runtime.active)
        self.assertEqual(self.entity.updates, [])
        persisted = await runtime_module.make_store(
            self.hass, self.entry.entry_id
        ).async_load()
        self.assertEqual(persisted["receipts"], {})

    async def test_real_options_property_issue_confirm_and_revoke(self):
        initial = await self.options()
        shown = await self.step(initial["flow_id"], {"next_step_id": "issue"})
        credential = shown["description_placeholders"]
        self.assertEqual(
            (await self.step(initial["flow_id"], {"confirm": True}))["type"],
            "create_entry",
        )
        self.assertTrue(
            self.runtime.authenticate(credential["key_id"], credential["secret"])
        )
        persisted = await runtime_module.make_store(
            self.hass, self.entry.entry_id
        ).async_load()
        self.assertNotIn(credential["secret"], str(persisted))
        initial = await self.options()
        await self.step(initial["flow_id"], {"next_step_id": "revoke"})
        self.assertEqual(
            (await self.step(initial["flow_id"], {"confirm": True}))["type"],
            "create_entry",
        )
        await integration.async_unload_entry(self.hass, self.entry)
        await integration.async_setup_entry(self.hass, self.entry)
        runtime = self.hass.data[DOMAIN].entries[self.entry.entry_id]
        self.assertFalse(
            runtime.authenticate(credential["key_id"], credential["secret"])
        )

    async def test_suppressed_revocation_write_cannot_report_success(self):
        initial = await self.options()
        await self.step(initial["flow_id"], {"next_step_id": "revoke"})
        with patch.object(
            Store, "_async_write_data", side_effect=WriteError("test write failure")
        ):
            with self.assertLogs("homeassistant.helpers.storage", level="ERROR"):
                result = await self.step(initial["flow_id"], {"confirm": True})
        self.assertEqual(result["reason"], "storage_unavailable")
        self.assertFalse(self.runtime.active)
        persisted = await runtime_module.make_store(
            self.hass, self.entry.entry_id
        ).async_load()
        self.assertEqual(persisted["credential"]["key_id"], "key-id")

    async def test_cancellation_drains_write_before_unload_and_reload(self):
        entered, release = asyncio.Event(), asyncio.Event()
        original = Store._async_write_data

        async def delayed(store, path, data):
            entered.set()
            await release.wait()
            await original(store, path, data)

        async def save():
            async with self.runtime.lock:
                data = deepcopy(self.runtime.data)
                data["receipts"]["op-1"] = {"uid": "uid-1", "state": "pending"}
                await self.runtime.save(data)

        with patch.object(Store, "_async_write_data", delayed):
            task = asyncio.create_task(save())
            await entered.wait()
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.sleep(0)
            self.assertFalse(self.runtime.active)
            self.assertTrue(self.runtime.lock.locked())
            unload = asyncio.create_task(
                integration.async_unload_entry(self.hass, self.entry)
            )
            await asyncio.sleep(0)
            self.assertFalse(unload.done())
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(await unload)
        await integration.async_setup_entry(self.hass, self.entry)
        runtime = self.hass.data[DOMAIN].entries[self.entry.entry_id]
        self.assertEqual(runtime.data["receipts"]["op-1"]["state"], "pending")
        result = await self.client.post(
            f"{PREFIX}/complete", headers=self.headers, json=self.body
        )
        self.assertEqual(result.status, 409)
        self.assertEqual((await result.json())["error"], "operation_uncertain")
        self.assertEqual(self.entity.updates, [])

    async def test_real_user_flow_context_and_selector(self):
        result = await self.client.post(
            "/api/config/config_entries/flow",
            headers={"X-Test-User": "admin"},
            json={"handler": DOMAIN},
        )
        self.assertEqual(result.status, 200)
        form = await result.json()
        self.assertEqual(form["type"], "form")
        selector = form["data_schema"][0]["selector"]["entity"]
        self.assertEqual(selector["filter"][0]["supported_features"], [4])
        flow = self.hass.config_entries.flow.async_get(form["flow_id"])
        self.assertEqual(flow["context"]["user_id"], self.admin.id)
        result = await self.client.post(
            "/api/config/config_entries/options/flow",
            headers={"X-Test-User": "user"},
            json={"handler": self.entry.entry_id},
        )
        self.assertEqual(result.status, 401)

    async def test_refresh_cannot_redisplay_secret(self):
        initial = await self.options()
        shown = await self.step(initial["flow_id"], {"next_step_id": "issue"})
        result = await self.client.get(
            f"/api/config/config_entries/options/flow/{initial['flow_id']}",
            headers={"X-Test-User": "admin"},
        )
        refreshed = await result.json()
        self.assertEqual(refreshed["reason"], "secret_already_displayed")
        self.assertNotIn(shown["description_placeholders"]["secret"], str(refreshed))

    async def test_background_and_import_flows_cannot_create_bindings(self):
        result = await self.hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": "user"},
            data={"entity_id": "todo.test", "user_id": self.admin.id},
        )
        self.assertEqual(result["reason"], "admin_required")
        with self.assertRaises(data_entry_flow.UnknownStep):
            await self.hass.config_entries.flow.async_init(
                DOMAIN, context={"source": "import"}, data={"entity_id": "todo.test"}
            )
        self.assertEqual(len(self.hass.config_entries.async_entries(DOMAIN)), 1)

    async def test_shutdown_cannot_acknowledge_deferred_storage(self):
        self.hass.set_state(CoreState.stopping)
        try:
            with self.assertRaises(runtime_module.BridgeError):
                await self.runtime.save(deepcopy(self.runtime.data))
            self.assertFalse(self.runtime.active)
        finally:
            self.hass.set_state(CoreState.not_running)

    async def test_unload_invalidates_before_waiting_for_lock(self):
        await self.runtime.lock.acquire()
        unload = asyncio.create_task(
            integration.async_unload_entry(self.hass, self.entry)
        )
        await asyncio.sleep(0)
        self.assertFalse(self.runtime.active)
        result = await self.client.get(f"{PREFIX}/items", headers=self.headers)
        self.assertEqual(result.status, 401)
        self.runtime.lock.release()
        self.assertTrue(await unload)


if __name__ == "__main__":
    unittest.main()
