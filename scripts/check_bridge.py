#!/usr/bin/env python3
"""Interactive HTTPS check, without credentials in arguments or redirect forwarding."""

import getpass
import json
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)
import uuid


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def origin(value):
    """Accept only an ASCII HTTPS origin, never userinfo or a hidden query."""
    value = value.strip()
    if value.endswith("/"):
        value = value[:-1]
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.path
            or parsed.username is not None
            or parsed.password is not None
            or any(c in value for c in "?#\\")
            or any(ord(c) <= 32 or ord(c) >= 127 for c in value)
            or (parsed.port is not None and not 1 <= parsed.port <= 65535)
        ):
            raise ValueError
    except ValueError:
        raise ValueError(
            "Expected an HTTPS origin without path, credentials or query"
        ) from None
    return value


def call(opener, base, headers, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(
        base + "/api/garmin_shopping_list_bridge/v1/" + path,
        data=data,
        headers={
            **headers,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="GET" if data is None else "POST",
    )
    try:
        with opener.open(request, timeout=20) as result:
            raw = result.read(20001)
            if result.status != 200 or len(raw) > 20000:
                raise ValueError("Unexpected status or oversized response")
            if result.headers.get_content_type() != "application/json":
                raise ValueError(
                    "Expected JSON; check proxy login/redirect configuration"
                )
            return json.loads(raw)
    except HTTPError as error:
        # Do not echo arbitrary proxy responses, URLs, request headers or secrets.
        raise ValueError(
            f"HTTP {error.code}; consult the README error contract"
        ) from None
    except (URLError, TimeoutError, OSError):
        raise ValueError(
            "HTTPS request failed; check connectivity, DNS and certificate trust"
        ) from None


def checked_list(data, binding):
    if (
        not isinstance(data, dict)
        or data.get("api_version") != 1
        or data.get("binding_id") != binding
        or not isinstance(data.get("items"), list)
        or len(data["items"]) > 100
    ):
        raise ValueError("Invalid list response or binding mismatch")
    seen = set()
    for item in data["items"]:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("uid"), str)
            or not 1 <= len(item["uid"]) <= 128
            or item["uid"] in seen
            or not isinstance(item.get("summary"), str)
            or item.get("status") not in ("needs_action", "completed")
        ):
            raise ValueError("Invalid list item")
        seen.add(item["uid"])
    return data["items"]


def main():
    base = origin(input("HTTPS Home Assistant origin: "))
    key_id = input("Watch Key ID: ").strip()
    binding = input("List Binding ID: ").strip()
    secret = getpass.getpass("Scoped watch secret (hidden): ")
    if (
        not key_id
        or not secret
        or not binding
        or len(key_id) > 64
        or len(secret) > 128
        or any(ord(c) <= 32 or ord(c) >= 127 for c in key_id + secret)
    ):
        raise ValueError("Enter the integration-issued credential and binding")
    headers = {"X-Garmin-Key-Id": key_id, "X-Garmin-Key": secret}
    opener = build_opener(
        ProxyHandler({}),
        NoRedirect(),
        HTTPSHandler(context=ssl.create_default_context()),
    )
    items = checked_list(call(opener, base, headers, "items"), binding)
    open_items = [item for item in items if item["status"] == "needs_action"]
    print(f"Authenticated read succeeded: {len(open_items)} unchecked items.")
    for index, item in enumerate(open_items, 1):
        # Escape control characters supplied by any unexpected/malicious provider.
        print(f"{index}. {json.dumps(item['summary'], ensure_ascii=True)}")
    if not open_items:
        return
    choice = input(
        "Optional: item number to complete, or Enter for read-only: "
    ).strip()
    if not choice:
        return
    if not choice.isdecimal() or not 1 <= int(choice) <= len(open_items):
        raise ValueError("Invalid selection; nothing sent")
    selected = open_items[int(choice) - 1]
    if input("Type COMPLETE to modify this test-list item: ") != "COMPLETE":
        print("Cancelled; nothing sent.")
        return
    operation = str(uuid.uuid4())
    receipt = call(
        opener,
        base,
        headers,
        "complete",
        {
            "binding_id": binding,
            "uid": selected["uid"],
            "operation_id": operation,
        },
    )
    if (
        not isinstance(receipt, dict)
        or receipt.get("operation_id") != operation
        or receipt.get("uid") != selected["uid"]
        or receipt.get("result") != "completed"
        or type(receipt.get("replayed")) is not bool
    ):
        raise ValueError(
            "Unrecognized receipt; inspect HA before trying another completion"
        )
    fresh = checked_list(call(opener, base, headers, "items"), binding)
    if any(
        item["uid"] == selected["uid"] and item["status"] == "needs_action"
        for item in fresh
    ):
        raise ValueError(
            "Receipt received, but item is still unchecked; inspect concurrent HA changes"
        )
    print("Completion receipt and fresh server state verified.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, EOFError, KeyboardInterrupt) as error:
        print(str(error) if isinstance(error, ValueError) else "Cancelled.")
        raise SystemExit(1) from None
