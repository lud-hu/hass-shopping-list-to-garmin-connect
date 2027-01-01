"""Standalone contract tests with HA service/storage doubles.

Run with: python3 -I tests/test_api.py
These tests do not claim to replace testing inside Home Assistant 2025.1+.
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from copy import deepcopy
from enum import IntFlag
import hashlib
import importlib
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from multidict import CIMultiDict


def load_modules():
    """Load only owned modules, without importing an installed older HA."""
    package_name = "_garmin_bridge_contract_test"
    package = ModuleType(package_name)
    package.__path__ = [str(Path(__file__).resolve().parents[1])]
    modules = {package_name: package}
    for name in (
        "homeassistant",
        "homeassistant.components",
        "homeassistant.components.todo",
        "homeassistant.config_entries",
        "homeassistant.core",
        "homeassistant.helpers",
        "homeassistant.helpers.http",
        "homeassistant.helpers.storage",
        "homeassistant.helpers.selector",
    ):
        modules[name] = ModuleType(name)

    class Features(IntFlag):
        UPDATE_TODO_ITEM = 4

    class Flow:
        def __init_subclass__(cls, **kwargs):
            super().__init_subclass__()

        def async_abort(self, **kwargs):
            return {"type": "abort", **kwargs}

        def async_show_form(self, **kwargs):
            return {"type": "form", **kwargs}

        def async_show_menu(self, **kwargs):
            return {"type": "menu", **kwargs}

        def async_create_entry(self, **kwargs):
            return {"type": "create_entry", **kwargs}

    modules["homeassistant.components.todo"].TodoListEntityFeature = Features
    modules["homeassistant.core"].HomeAssistant = object
    modules["homeassistant.core"].callback = lambda function: function
    modules["homeassistant.config_entries"].ConfigFlow = Flow
    modules["homeassistant.config_entries"].OptionsFlow = Flow
    modules["homeassistant.helpers.selector"].EntitySelector = lambda config: str
    modules["homeassistant.helpers.storage"].Store = object
    modules["homeassistant.helpers.http"].HomeAssistantView = object
    modules["homeassistant.helpers.http"].current_request = ContextVar(
        "test_request", default=None
    )
    with patch.dict(sys.modules, modules):
        runtime = importlib.import_module(f"{package_name}.runtime")
        api = importlib.import_module(f"{package_name}.api")
        flow = importlib.import_module(f"{package_name}.config_flow")
    return runtime, api, flow


runtime_module, api, flow_module = load_modules()


class MemoryStore:
    def __init__(self, data):
        self.data = deepcopy(data)
        self.fail = False
        self.history = []

    async def async_save(self, data):
        if self.fail:
            raise OSError("private provider error")
        self.data = deepcopy(data)
        self.history.append(deepcopy(data))


class Content:
    def __init__(self, data):
        self.data = data

    async def read(self, size):
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk


class Request:
    def __init__(
        self, data=b"", *, secret="watch-secret", key_id="key-id", length=None
    ):
        self.headers = CIMultiDict({"X-Garmin-Key-Id": key_id, "X-Garmin-Key": secret})
        self.query = {}
        self.content_type = "application/json"
        self.content_length = length
        self.content = Content(data)


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.data = {
            "entity_id": "todo.test",
            "binding_id": "b" * 32,
            "credential": {
                "key_id": "key-id",
                "verifier": hashlib.sha256(b"watch-secret").hexdigest(),
                "expires_at": 9999999999,
            },
            "receipts": {},
        }
        self.store = MemoryStore(self.data)
        self.runtime = runtime_module.EntryRuntime(
            "entry", "todo.test", "b" * 32, self.store, deepcopy(self.data)
        )
        self.bridge = runtime_module.BridgeRuntime(entries={"entry": self.runtime})
        self.list = [{"uid": "uid-1", "summary": "Milk", "status": "needs_action"}]
        self.calls = []
        self.update_count = 0
        self.get_hook = None
        self.state = SimpleNamespace(
            state="1",
            attributes={"friendly_name": "Groceries", "supported_features": 4},
        )

        async def service(domain, name, data, **kwargs):
            self.calls.append((domain, name, deepcopy(data), kwargs))
            if name == "get_items":
                if self.get_hook:
                    await self.get_hook()
                return {"todo.test": {"items": deepcopy(self.list)}}
            self.update_count += 1
            self.assertEqual(self.store.data["receipts"]["op-1"]["state"], "pending")
            for item in self.list:
                if item["uid"] == data["item"]:
                    item["status"] = data["status"]

        self.hass = SimpleNamespace(
            data={"garmin_shopping_list_bridge": self.bridge},
            states=SimpleNamespace(get=lambda entity: self.state),
            services=SimpleNamespace(async_call=service),
        )
        self.items_view = api.ItemsView(self.hass)
        self.complete_view = api.CompleteView(self.hass)

    def post_request(self, **overrides):
        data = {"binding_id": "b" * 32, "uid": "uid-1", "operation_id": "op-1"}
        data.update(overrides)
        return Request(json.dumps(data).encode())

    def decoded(self, result):
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        return json.loads(result.body)

    async def test_items_and_service_contract(self):
        self.list.append({"uid": "uid-2", "summary": "Eggs", "status": "completed"})
        result = await self.items_view.get(Request())
        self.assertEqual(result.status, 200)
        data = self.decoded(result)
        self.assertEqual(data["api_version"], 1)
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["uid"], "uid-1")
        self.assertNotIn(b"Eggs", result.body)
        self.assertEqual(
            self.calls[0],
            (
                "todo",
                "get_items",
                {"entity_id": "todo.test", "status": ["needs_action"]},
                {"blocking": True, "return_response": True},
            ),
        )

    async def test_completed_history_uses_no_watch_budget(self):
        self.list.extend(
            {"uid": f"old-{index}", "summary": "x" * 1000, "status": "completed"}
            for index in range(1000)
        )
        result = await self.items_view.get(Request())
        self.assertEqual(result.status, 200)
        self.assertEqual(len(self.decoded(result)["items"]), 1)
        self.assertLess(len(result.body), 1000)
        result = await self.complete_view.post(self.post_request())
        self.assertEqual(result.status, 200)
        self.assertEqual(self.update_count, 1)
        self.assertEqual(self.list[0]["status"], "completed")
        self.assertTrue(all(item["status"] == "completed" for item in self.list[1:]))
        result = await self.items_view.get(Request())
        self.assertEqual(result.status, 200)
        self.assertEqual(self.decoded(result)["items"], [])

    async def test_open_limit_ignores_completed_history(self):
        self.list = [
            {"uid": f"open-{index}", "summary": "Milk", "status": "needs_action"}
            for index in range(100)
        ] + [
            {"uid": f"old-{index}", "summary": "x" * 1000, "status": "completed"}
            for index in range(1000)
        ]
        result = await self.items_view.get(Request())
        self.assertEqual(result.status, 200)
        self.assertEqual(len(self.decoded(result)["items"]), 100)
        self.list.append(
            {"uid": "one-too-many", "summary": "Milk", "status": "needs_action"}
        )
        result = await self.items_view.get(Request())
        self.assertEqual(result.status, 413)
        self.assertEqual(self.decoded(result)["error"], "too_many_items")

    async def test_completed_item_receipt_without_mutation(self):
        self.list[0]["status"] = "completed"
        first = await self.complete_view.post(self.post_request())
        self.assertEqual(first.status, 200)
        self.assertFalse(self.decoded(first)["replayed"])
        replay = await self.complete_view.post(self.post_request())
        self.assertEqual(replay.status, 200)
        self.assertTrue(self.decoded(replay)["replayed"])
        self.assertEqual(self.update_count, 0)

    async def test_completed_history_ambiguity_still_blocks_mutation(self):
        self.list.insert(0, {"uid": "other", "summary": "uid-1", "status": "completed"})
        result = await self.items_view.get(Request())
        self.assertEqual(len(self.decoded(result)["items"]), 1)
        result = await self.complete_view.post(self.post_request())
        self.assertEqual(result.status, 409)
        self.assertEqual(self.decoded(result)["error"], "ambiguous_item_identifier")
        self.assertEqual(self.update_count, 0)
        self.assertEqual(self.store.history, [])

    async def test_duplicate_target_uids_fail_closed(self):
        self.list.append({"uid": "uid-1", "summary": "Other", "status": "completed"})
        result = await self.complete_view.post(self.post_request())
        self.assertEqual(result.status, 503)
        self.assertEqual(self.update_count, 0)
        self.assertEqual(self.store.history, [])

    async def test_update_must_confirm_completed_status_not_just_absence(self):
        service = self.hass.services.async_call

        async def delete_instead_of_complete(domain, name, data, **kwargs):
            if name == "update_item":
                self.list = []
                return None
            return await service(domain, name, data, **kwargs)

        self.hass.services.async_call = delete_instead_of_complete
        result = await self.complete_view.post(self.post_request())
        self.assertEqual(result.status, 409)
        self.assertEqual(self.decoded(result)["error"], "completion_not_verified")
        self.assertEqual(self.store.data["receipts"]["op-1"]["state"], "pending")

    async def test_restart_replay_does_not_complete_reopened_item(self):
        first = await self.complete_view.post(self.post_request())
        self.assertEqual(first.status, 200)
        self.assertFalse(self.decoded(first)["replayed"])
        self.list[0]["status"] = "needs_action"
        self.runtime.data = deepcopy(self.store.data)
        replay = await self.complete_view.post(self.post_request())
        self.assertTrue(self.decoded(replay)["replayed"])
        self.assertEqual(self.update_count, 1)
        self.assertEqual(self.list[0]["status"], "needs_action")
        conflict = await self.complete_view.post(self.post_request(uid="different"))
        self.assertEqual(conflict.status, 409)

    async def test_capacity_fails_before_service_call(self):
        self.runtime.data["receipts"] = {
            str(index): {"uid": "uid-1", "state": "completed"} for index in range(2000)
        }
        result = await self.complete_view.post(self.post_request())
        self.assertEqual(result.status, 507)
        self.assertEqual(self.calls, [])

    async def test_pending_restart_never_repeats_update(self):
        self.runtime.data["receipts"]["op-1"] = {"uid": "uid-1", "state": "pending"}
        result = await self.complete_view.post(self.post_request())
        self.assertEqual(result.status, 409)
        self.assertEqual(self.update_count, 0)
        self.list[0]["status"] = "completed"
        result = await self.complete_view.post(self.post_request())
        self.assertEqual(result.status, 200)
        self.assertTrue(self.decoded(result)["replayed"])

    async def test_bad_auth_expiry_revocation_and_global_limit(self):
        for request in (Request(secret="wrong"), Request(key_id="unknown")):
            result = await self.items_view.get(request)
            self.assertEqual(result.status, 401)
            self.decoded(result)
        self.runtime.data["credential"]["expires_at"] = 0
        self.assertEqual((await self.items_view.get(Request())).status, 401)
        self.runtime.data["credential"] = None
        self.assertEqual((await self.items_view.get(Request())).status, 401)
        self.bridge.limiter = runtime_module.RateLimiter(1)
        await self.items_view.get(Request())
        result = await self.items_view.get(Request())
        self.assertEqual(result.status, 429)
        self.assertEqual(self.calls, [])

    async def test_per_key_limit(self):
        self.runtime.limiter = runtime_module.RateLimiter(1)
        await self.items_view.get(Request())
        self.assertEqual((await self.items_view.get(Request())).status, 429)

    async def test_wrong_secret_cannot_consume_or_probe_credential_quota(self):
        self.runtime.limiter = runtime_module.RateLimiter(1)
        for _ in range(3):
            self.assertEqual(
                (await self.items_view.get(Request(secret="wrong"))).status, 401
            )
        self.assertEqual(len(self.runtime.limiter.requests), 0)
        self.assertEqual((await self.items_view.get(Request())).status, 200)
        self.assertEqual(
            (await self.items_view.get(Request(secret="wrong"))).status, 401
        )
        self.assertEqual((await self.items_view.get(Request())).status, 429)

    async def test_strict_json(self):
        cases = [
            (b'{"uid":"one","uid":"two"}', 400),
            (b"{}", 400),
            (b"[]", 400),
            (b"\xff", 400),
            (b"x" * 2049, 413),
        ]
        for body, expected in cases:
            with self.subTest(body=body[:40]):
                result = await self.complete_view.post(Request(body))
                self.assertEqual(result.status, expected)
                self.decoded(result)
        for overrides in (
            {"entity_id": "todo.other"},
            {"uid": "x" * 129},
            {"uid": "bad\n"},
        ):
            result = await self.complete_view.post(self.post_request(**overrides))
            self.assertEqual(result.status, 400)
        result = await self.complete_view.post(self.post_request(binding_id="other"))
        self.assertEqual(result.status, 409)
        self.assertEqual(self.calls, [])

    async def test_limits_and_invalid_items(self):
        for items, expected in (
            ([{"uid": "x", "summary": "x" * 257, "status": "needs_action"}], 413),
            ([{"uid": "x", "summary": "bad\n", "status": "needs_action"}], 503),
            ([{"uid": "x", "summary": "ok", "status": "invalid"}], 503),
            (self.list * 101, 413),
            (
                [
                    {"uid": str(i), "summary": "a" * 256, "status": "needs_action"}
                    for i in range(100)
                ],
                413,
            ),
        ):
            self.list = items
            result = await self.items_view.get(Request())
            self.assertEqual(result.status, expected)
            self.assertLessEqual(len(result.body), 20000)

    async def test_storage_failure_is_closed_before_mutation(self):
        self.store.fail = True
        result = await self.complete_view.post(self.post_request())
        self.assertEqual(result.status, 503)
        self.assertEqual(self.update_count, 0)
        self.assertFalse(self.runtime.active)
        self.assertNotIn(b"private", result.body)
        self.assertEqual((await self.items_view.get(Request())).status, 401)

    async def test_cancelled_store_write_disables_runtime(self):
        async def cancelled(data):
            raise asyncio.CancelledError

        self.store.async_save = cancelled
        with self.assertRaises(asyncio.CancelledError):
            await self.runtime.save(deepcopy(self.runtime.data))
        self.assertFalse(self.runtime.active)

    async def test_concurrent_same_operation_mutates_once(self):
        results = await asyncio.gather(
            self.complete_view.post(self.post_request()),
            self.complete_view.post(self.post_request()),
        )
        self.assertEqual([result.status for result in results], [200, 200])
        self.assertEqual(self.update_count, 1)
        self.assertEqual(
            [self.decoded(result)["replayed"] for result in results], [False, True]
        )

    async def test_unload_during_get_prevents_pending_mutation(self):
        async def unload():
            self.runtime.active = False
            self.bridge.entries.pop("entry")

        self.get_hook = unload
        result = await self.complete_view.post(self.post_request())
        self.assertEqual(result.status, 401)
        self.assertEqual(self.update_count, 0)
        self.assertEqual(self.store.history, [])

    async def test_queued_request_rechecks_auth(self):
        await self.runtime.lock.acquire()
        task = asyncio.create_task(self.complete_view.post(self.post_request()))
        await asyncio.sleep(0)
        self.runtime.data["credential"] = None
        self.runtime.lock.release()
        result = await task
        self.assertEqual(result.status, 401)
        self.assertEqual(self.calls, [])

    async def test_ambiguous_uid_is_not_mutated(self):
        self.list.insert(
            0, {"uid": "uid-2", "summary": "uid-1", "status": "needs_action"}
        )
        result = await self.complete_view.post(self.post_request())
        self.assertEqual(result.status, 409)
        self.assertEqual(self.update_count, 0)
        self.assertEqual(self.store.history, [])
        self.list.pop(0)
        self.assertEqual(
            (await self.complete_view.post(self.post_request())).status, 200
        )

    async def test_storage_validation(self):
        self.assertTrue(
            runtime_module.validate_storage(self.data, "todo.test", "b" * 32)
        )
        self.assertFalse(
            runtime_module.validate_storage(self.data, "todo.other", "b" * 32)
        )
        self.data["receipts"]["op"] = {"uid": "uid-1", "state": "invalid"}
        self.assertFalse(
            runtime_module.validate_storage(self.data, "todo.test", "b" * 32)
        )

    async def options(self, admin=True):
        async def get_user(user_id):
            return SimpleNamespace(is_admin=admin, is_active=True)

        self.hass.auth = SimpleNamespace(async_get_user=get_user)
        flow = flow_module.GarminShoppingListOptionsFlow()
        flow.hass = self.hass
        flow.context = {"user_id": "admin"}
        flow.config_entry = SimpleNamespace(entry_id="entry")
        return flow

    async def test_credential_confirm_persists_only_verifier(self):
        flow = await self.options()
        result = await flow.async_step_issue()
        placeholders = result["description_placeholders"]
        secret = placeholders["secret"]
        self.assertEqual(len(secret), 43)
        self.assertNotIn(secret, json.dumps(self.store.data))
        self.assertEqual(self.store.data["credential"]["key_id"], "key-id")
        result = await flow.async_step_confirm({"confirm": True})
        self.assertEqual(result["type"], "create_entry")
        self.assertNotIn(secret, json.dumps(self.store.data))
        self.assertTrue(self.runtime.authenticate(placeholders["key_id"], secret))
        self.assertFalse(self.runtime.authenticate("key-id", "watch-secret"))

    async def test_credential_changes_clear_receipts_but_only_issue_resets_quota(self):
        for action in ("issue", "revoke"):
            with self.subTest(action=action):
                self.runtime.data["receipts"]["op-1"] = {
                    "uid": "uid-1",
                    "state": "completed",
                }
                self.assertTrue(self.runtime.limiter.allow())
                flow = await self.options()
                if action == "issue":
                    await flow.async_step_issue()
                    result = await flow.async_step_confirm({"confirm": True})
                else:
                    await flow.async_step_revoke()
                    result = await flow.async_step_revoke({"confirm": True})
                self.assertEqual(result["type"], "create_entry")
                self.assertEqual(self.store.data["receipts"], {})
                self.assertEqual(
                    len(self.runtime.limiter.requests), 0 if action == "issue" else 1
                )

    async def test_non_admin_cannot_issue_or_revoke(self):
        flow = await self.options(admin=False)
        for method in (
            flow.async_step_init,
            flow.async_step_issue,
            flow.async_step_revoke,
        ):
            result = await method()
            self.assertEqual(result["reason"], "admin_required")
        self.assertEqual(self.store.history, [])

    async def test_admin_demotion_during_confirmation_is_checked(self):
        flow = await self.options()
        await flow.async_step_issue()

        async def demoted(user_id):
            return SimpleNamespace(is_admin=False, is_active=True)

        self.hass.auth.async_get_user = demoted
        result = await flow.async_step_confirm({"confirm": True})
        self.assertEqual(result["reason"], "admin_required")
        self.assertEqual(self.store.history, [])

    async def test_revocation_persists_and_refresh_does_not_show_secret(self):
        flow = await self.options()
        await flow.async_step_issue()
        result = await flow.async_step_confirm()
        self.assertEqual(result["reason"], "secret_already_displayed")
        await flow.async_step_revoke()
        result = await flow.async_step_revoke({"confirm": True})
        self.assertEqual(result["type"], "create_entry")
        self.runtime.data = deepcopy(self.store.data)
        self.assertFalse(self.runtime.authenticate("key-id", "watch-secret"))

    async def test_concurrent_issuance_cannot_overwrite_winner(self):
        first, second = await self.options(), await self.options()
        await first.async_step_issue()
        await second.async_step_issue()
        results = await asyncio.gather(
            first.async_step_confirm({"confirm": True}),
            second.async_step_confirm({"confirm": True}),
        )
        self.assertEqual(results[0]["type"], "create_entry")
        self.assertEqual(results[1]["reason"], "credential_changed")
        self.assertEqual(len(self.store.history), 1)

    async def test_revoke_empty_slot_invalidates_pending_issuance(self):
        self.runtime.data["credential"] = None
        issue, revoke = await self.options(), await self.options()
        await issue.async_step_issue()
        await revoke.async_step_revoke()
        self.assertEqual(
            (await revoke.async_step_revoke({"confirm": True}))["type"], "create_entry"
        )
        result = await issue.async_step_confirm({"confirm": True})
        self.assertEqual(result["reason"], "credential_changed")
        self.assertIsNone(self.store.data["credential"])

    async def test_stale_revocation_cannot_revoke_replacement(self):
        issue, revoke = await self.options(), await self.options()
        await revoke.async_step_revoke()
        shown = await issue.async_step_issue()
        await issue.async_step_confirm({"confirm": True})
        result = await revoke.async_step_revoke({"confirm": True})
        self.assertEqual(result["reason"], "credential_changed")
        self.assertTrue(
            self.runtime.authenticate(
                shown["description_placeholders"]["key_id"],
                shown["description_placeholders"]["secret"],
            )
        )

    async def test_reload_invalidates_pending_credential_flows(self):
        issue, revoke = await self.options(), await self.options()
        await issue.async_step_issue()
        await revoke.async_step_revoke()
        self.runtime.active = False
        self.bridge.entries["entry"] = runtime_module.EntryRuntime(
            "entry", "todo.test", "b" * 32, self.store, deepcopy(self.store.data)
        )
        self.assertEqual(
            (await issue.async_step_confirm({"confirm": True}))["reason"],
            "entry_unavailable",
        )
        self.assertEqual(
            (await revoke.async_step_revoke({"confirm": True}))["reason"],
            "entry_unavailable",
        )
        self.assertEqual(self.store.history, [])

    async def test_request_user_cannot_take_over_another_admin_flow(self):
        flow = await self.options()
        token = flow_module.current_request.set(
            {"hass_user": SimpleNamespace(id="other-admin")}
        )
        try:
            result = await flow.async_step_issue()
        finally:
            flow_module.current_request.reset(token)
        self.assertEqual(result["reason"], "admin_required")
        self.assertEqual(self.store.history, [])

    async def test_config_flow_requires_admin_and_new_binding(self):
        await self.options()
        flow = flow_module.GarminShoppingListConfigFlow()
        flow.hass = self.hass
        flow.context = {}
        result = await flow.async_step_user({"entity_id": "todo.test"})
        self.assertEqual(result["reason"], "admin_required")
        token = flow_module.current_request.set(
            {"hass_user": SimpleNamespace(id="admin")}
        )
        try:
            result = await flow.async_step_user({"entity_id": "todo.test"})
        finally:
            flow_module.current_request.reset(token)
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(flow.context["user_id"], "admin")
        first_binding = result["data"]["binding_id"]
        result = await flow.async_step_user({"entity_id": "todo.test"})
        self.assertNotEqual(first_binding, result["data"]["binding_id"])


if __name__ == "__main__":
    unittest.main()
