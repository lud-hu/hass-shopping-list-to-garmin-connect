"""Bounded runtime state and durable credential/operation storage."""

from __future__ import annotations

import asyncio
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import hmac
import time
from typing import Any
import unicodedata

from homeassistant.components.todo import TodoListEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, MAX_OPERATION_ID, MAX_RECEIPTS, MAX_UID


class BridgeError(Exception):
    """An intentionally public, secret-free API error."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def valid_text(value: Any, maximum: int) -> bool:
    """Reject empty, overlong and control-bearing text (including surrogates)."""
    return (
        isinstance(value, str)
        and 0 < len(value) <= maximum
        and not any(unicodedata.category(char).startswith("C") for char in value)
    )


def supports_update(hass: HomeAssistant, entity_id: str) -> bool:
    """Check the exact entity rather than trusting selector filtering."""
    state = hass.states.get(entity_id)
    if not entity_id.startswith("todo.") or state is None:
        return False
    features = state.attributes.get("supported_features", 0)
    return isinstance(features, int) and bool(
        features & TodoListEntityFeature.UPDATE_TODO_ITEM
    )


class RateLimiter:
    """One fixed-size rolling window, never indexed by attacker-controlled IDs."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.requests: deque[float] = deque(maxlen=limit)

    def allow(self) -> bool:
        now = time.monotonic()
        while self.requests and self.requests[0] <= now - 60:
            self.requests.popleft()
        if len(self.requests) == self.limit:
            return False
        self.requests.append(now)
        return True


@dataclass
class EntryRuntime:
    """All persistent writes and list access are serialized by this lock."""

    entry_id: str
    entity_id: str
    binding_id: str
    store: Store
    data: dict[str, Any]
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    limiter: RateLimiter = field(default_factory=lambda: RateLimiter(60))
    active: bool = True
    credential_revision: int = 0

    def authenticate(self, key_id: str, secret: str) -> bool:
        credential = self.data.get("credential")
        if not self.active or not credential:
            return False
        return (
            hmac.compare_digest(credential["key_id"], key_id)
            and credential["expires_at"] > time.time()
            and hmac.compare_digest(
                credential["verifier"],
                hashlib.sha256(secret.encode("utf-8")).hexdigest(),
            )
        )

    async def save(self, data: dict[str, Any]) -> None:
        """Publish state only after persistence; storage failure disables access."""
        write = asyncio.create_task(self.store.async_save(deepcopy(data)))
        try:
            await asyncio.shield(write)
        except asyncio.CancelledError:
            self.active = False
            # Keep the operation lock until executor-backed storage has settled,
            # including repeated cancellation, so reload cannot race an old write.
            while not write.done():
                try:
                    await asyncio.shield(write)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not write.cancelled():
                write.exception()
            raise
        except Exception:
            self.active = False
            raise BridgeError(503, "storage_unavailable") from None
        self.data = data


@dataclass
class BridgeRuntime:
    """Views retain only hass, and resolve this registry for each request."""

    entries: dict[str, EntryRuntime] = field(default_factory=dict)
    limiter: RateLimiter = field(default_factory=lambda: RateLimiter(600))


class VerifiedStore(Store):
    """Verify disk state because HA Store suppresses some write exceptions."""

    async def async_save(self, data: dict[str, Any]) -> None:
        if self.hass.is_stopping:
            raise BridgeError(503, "storage_unavailable")
        await super().async_save(data)
        # A fresh Store avoids reading this instance's queued in-memory data.
        persisted = await Store(self.hass, self.version, self.key).async_load()
        if persisted != data:
            raise BridgeError(503, "storage_unavailable")


def make_store(hass: HomeAssistant, entry_id: str) -> Store:
    """Use a separate HA Store per immutable binding."""
    return VerifiedStore(
        hass, 1, f"{DOMAIN}.{entry_id}", private=True, atomic_writes=True
    )


def validate_storage(data: Any, entity_id: str, binding_id: str) -> bool:
    """Fail closed rather than silently discarding credentials or receipts."""
    if not isinstance(data, dict) or set(data) != {
        "entity_id",
        "binding_id",
        "credential",
        "receipts",
    }:
        return False
    if data["entity_id"] != entity_id or data["binding_id"] != binding_id:
        return False
    credential = data["credential"]
    if credential is not None:
        if not isinstance(credential, dict) or set(credential) != {
            "key_id",
            "verifier",
            "expires_at",
        }:
            return False
        if (
            not valid_text(credential["key_id"], 64)
            or not isinstance(credential["verifier"], str)
            or len(credential["verifier"]) != 64
            or any(c not in "0123456789abcdef" for c in credential["verifier"])
            or type(credential["expires_at"]) is not int
        ):
            return False
    receipts = data["receipts"]
    if not isinstance(receipts, dict) or len(receipts) > MAX_RECEIPTS:
        return False
    return all(
        valid_text(operation_id, MAX_OPERATION_ID)
        and isinstance(receipt, dict)
        and set(receipt) == {"uid", "state"}
        and valid_text(receipt["uid"], MAX_UID)
        and receipt["state"] in ("pending", "completed")
        for operation_id, receipt in receipts.items()
    )
