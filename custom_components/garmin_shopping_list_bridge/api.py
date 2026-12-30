"""Authenticated, bounded HTTP API; never expose arbitrary HA services."""

from __future__ import annotations

import asyncio
from copy import deepcopy
import json
from typing import Any

from aiohttp import web

from homeassistant.core import HomeAssistant
from homeassistant.helpers.http import HomeAssistantView

from .const import (
    API_PREFIX,
    DOMAIN,
    MAX_BODY_BYTES,
    MAX_ITEMS,
    MAX_OPERATION_ID,
    MAX_RECEIPTS,
    MAX_RESPONSE_BYTES,
    MAX_SUMMARY,
    MAX_UID,
)
from .runtime import BridgeError, EntryRuntime, supports_update, valid_text


def response(data: dict[str, Any], status: int = 200) -> web.Response:
    """Apply the same byte ceiling and cache policy to every API response."""
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_RESPONSE_BYTES:
        body = b'{"error":"response_too_large"}'
        status = 413
    headers = {"Cache-Control": "no-store"}
    if status == 429:
        headers["Retry-After"] = "60"
    return web.Response(
        body=body, status=status, content_type="application/json", headers=headers
    )


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON keys rather than silently accepting the last one."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


async def read_completion(request: web.Request) -> dict[str, str]:
    """Read at most 2049 decoded bytes, including chunked requests."""
    if request.content_length is not None and request.content_length > MAX_BODY_BYTES:
        raise BridgeError(413, "body_too_large")
    if request.content_type != "application/json":
        raise BridgeError(415, "json_required")
    if request.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise BridgeError(415, "content_encoding_not_supported")
    raw = bytearray()
    try:
        async with asyncio.timeout(10):
            while True:
                chunk = await request.content.read(MAX_BODY_BYTES + 1 - len(raw))
                if not chunk:
                    break
                raw.extend(chunk)
                if len(raw) > MAX_BODY_BYTES:
                    raise BridgeError(413, "body_too_large")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        raise BridgeError(400, "invalid_json") from None
    except TimeoutError:
        raise BridgeError(408, "body_timeout") from None
    if not isinstance(data, dict) or set(data) != {"binding_id", "uid", "operation_id"}:
        raise BridgeError(400, "invalid_fields")
    if not (
        valid_text(data["binding_id"], 64)
        and valid_text(data["uid"], MAX_UID)
        and valid_text(data["operation_id"], MAX_OPERATION_ID)
    ):
        raise BridgeError(400, "invalid_identifier")
    return data


class BridgeView(HomeAssistantView):
    """Own authentication applies even when HA already authenticated the caller."""

    requires_auth = False
    cors_allowed = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    def check_live(self, runtime: EntryRuntime, key_id: str, secret: str) -> None:
        registry = self.hass.data[DOMAIN].entries
        if registry.get(runtime.entry_id) is not runtime or not runtime.authenticate(
            key_id, secret
        ):
            raise BridgeError(401, "unauthorized")

    async def handle(self, request: web.Request, *, complete: bool) -> web.Response:
        """Limit before authentication; resolve runtimes afresh and recheck in lock."""
        try:
            bridge = self.hass.data[DOMAIN]
            if not bridge.limiter.allow():
                raise BridgeError(429, "rate_limited")
            key_ids = request.headers.getall("X-Garmin-Key-Id", [])
            secrets = request.headers.getall("X-Garmin-Key", [])
            if len(key_ids) != 1 or len(secrets) != 1:
                raise BridgeError(401, "unauthorized")
            key_id, secret = key_ids[0], secrets[0]
            if not (
                valid_text(key_id, 64)
                and key_id.isascii()
                and valid_text(secret, 128)
                and secret.isascii()
            ):
                raise BridgeError(401, "unauthorized")
            runtime = next(
                (
                    entry
                    for entry in bridge.entries.values()
                    if (credential := entry.data.get("credential"))
                    and credential["key_id"] == key_id
                ),
                None,
            )
            if runtime is None:
                raise BridgeError(401, "unauthorized")
            self.check_live(runtime, key_id, secret)
            if not runtime.limiter.allow():
                raise BridgeError(429, "rate_limited")
            if request.query:
                raise BridgeError(400, "query_not_allowed")
            data = await read_completion(request) if complete else None
            async with runtime.lock:
                self.check_live(runtime, key_id, secret)
                if data is not None:
                    return await self.complete(runtime, data, key_id, secret)
                payload = await self.items(runtime)
                self.check_live(runtime, key_id, secret)
                return response(payload)
        except BridgeError as error:
            return response({"error": error.code}, error.status)
        except Exception:
            # Provider errors can contain private data. Do not log or return them.
            return response({"error": "data_unavailable"}, 503)

    async def fetch_items(
        self, runtime: EntryRuntime, *, only_open: bool = False
    ) -> tuple[str, list[dict[str, Any]]]:
        """Use full history only for internal identity and completion checks."""
        state = self.hass.states.get(runtime.entity_id)
        if (
            state is None
            or state.state in ("unavailable", "unknown")
            or not supports_update(self.hass, runtime.entity_id)
        ):
            raise BridgeError(503, "list_unavailable")
        title = state.attributes.get("friendly_name", runtime.entity_id)
        if not valid_text(title, MAX_SUMMARY):
            if isinstance(title, str) and len(title) > MAX_SUMMARY:
                raise BridgeError(413, "title_too_large")
            raise BridgeError(503, "invalid_list_data")
        data: dict[str, Any] = {"entity_id": runtime.entity_id}
        if only_open:
            data["status"] = ["needs_action"]
        result = await self.hass.services.async_call(
            "todo",
            "get_items",
            data,
            blocking=True,
            return_response=True,
        )
        if (
            not isinstance(result, dict)
            or not isinstance(entity_result := result.get(runtime.entity_id), dict)
            or not isinstance(raw_items := entity_result.get("items"), list)
            or any(not isinstance(item, dict) for item in raw_items)
        ):
            raise BridgeError(503, "invalid_list_data")
        return title, raw_items

    async def items(self, runtime: EntryRuntime) -> dict[str, Any]:
        """Return the complete open set; completed history uses no watch budget."""
        title, raw_items = await self.fetch_items(runtime, only_open=True)
        # Also filter defensively if a provider returns completed entries anyway.
        raw_items = [item for item in raw_items if item.get("status") != "completed"]
        if len(raw_items) > MAX_ITEMS:
            raise BridgeError(413, "too_many_items")
        items = []
        seen = set()
        for item in raw_items:
            uid, summary, status = (
                item.get("uid"),
                item.get("summary"),
                item.get("status"),
            )
            if (
                isinstance(uid, str)
                and len(uid) > MAX_UID
                or isinstance(summary, str)
                and len(summary) > MAX_SUMMARY
            ):
                raise BridgeError(413, "item_too_large")
            if (
                not valid_text(uid, MAX_UID)
                or not valid_text(summary, MAX_SUMMARY)
                or status != "needs_action"
                or uid in seen
            ):
                raise BridgeError(503, "invalid_list_data")
            seen.add(uid)
            items.append({"uid": uid, "summary": summary, "status": status})
        payload = {
            "api_version": 1,
            "binding_id": runtime.binding_id,
            "title": title,
            "items": items,
        }
        if (
            len(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
                    "utf-8"
                )
            )
            > MAX_RESPONSE_BYTES
        ):
            raise BridgeError(413, "response_too_large")
        return payload

    async def find_item(self, runtime: EntryRuntime, uid: str) -> dict[str, Any] | None:
        """Inspect history without applying watch transport limits to old items."""
        _, items = await self.fetch_items(runtime)
        found = None
        first_match = None
        for item in items:
            if first_match is None and uid in (item.get("uid"), item.get("summary")):
                first_match = item
            if item.get("uid") == uid:
                if found is not None or item.get("status") not in (
                    "needs_action",
                    "completed",
                ):
                    raise BridgeError(503, "invalid_list_data")
                found = item
        # HA updates the first UID OR summary match, including completed history.
        if (
            found is not None
            and found["status"] != "completed"
            and first_match.get("uid") != uid
        ):
            raise BridgeError(409, "ambiguous_item_identifier")
        return found

    async def complete(
        self, runtime: EntryRuntime, data: dict[str, str], key_id: str, secret: str
    ) -> web.Response:
        """Reserve durably before mutation; never repeat an uncertain operation."""
        if data["binding_id"] != runtime.binding_id:
            raise BridgeError(409, "binding_mismatch")
        uid, operation_id = data["uid"], data["operation_id"]
        receipt = runtime.data["receipts"].get(operation_id)
        replayed = receipt is not None
        if receipt is not None:
            if receipt["uid"] != uid:
                raise BridgeError(409, "operation_conflict")
            if receipt["state"] == "completed":
                return response(
                    {
                        "operation_id": operation_id,
                        "uid": uid,
                        "result": "completed",
                        "replayed": True,
                    }
                )
        elif len(runtime.data["receipts"]) >= MAX_RECEIPTS:
            raise BridgeError(507, "receipt_capacity_reached")
        item = await self.find_item(runtime, uid)
        self.check_live(runtime, key_id, secret)
        if item is None:
            raise BridgeError(404, "item_not_found")
        if receipt is not None and item["status"] != "completed":
            raise BridgeError(409, "operation_uncertain")
        if receipt is None:
            updated = deepcopy(runtime.data)
            updated["receipts"][operation_id] = {"uid": uid, "state": "pending"}
            await runtime.save(updated)
        self.check_live(runtime, key_id, secret)
        if item["status"] != "completed":
            await self.hass.services.async_call(
                "todo",
                "update_item",
                {"entity_id": runtime.entity_id, "item": uid, "status": "completed"},
                blocking=True,
            )
            self.check_live(runtime, key_id, secret)
            verified = await self.find_item(runtime, uid)
            if verified is None or verified["status"] != "completed":
                raise BridgeError(409, "completion_not_verified")
        self.check_live(runtime, key_id, secret)
        updated = deepcopy(runtime.data)
        updated["receipts"][operation_id]["state"] = "completed"
        await runtime.save(updated)
        return response(
            {
                "operation_id": operation_id,
                "uid": uid,
                "result": "completed",
                "replayed": replayed,
            }
        )


class ItemsView(BridgeView):
    """Read the bound list."""

    url = f"{API_PREFIX}/items"
    name = f"api:{DOMAIN}:v1:items"

    async def get(self, request: web.Request) -> web.Response:
        return await self.handle(request, complete=False)


class CompleteView(BridgeView):
    """Complete one UID on the bound list."""

    url = f"{API_PREFIX}/complete"
    name = f"api:{DOMAIN}:v1:complete"

    async def post(self, request: web.Request) -> web.Response:
        return await self.handle(request, complete=True)
