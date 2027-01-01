#!/usr/bin/env python3
"""Generate private sideload properties, never put a secret in process arguments."""

import getpass
import os
from pathlib import Path
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET


def main():
    root = Path(__file__).resolve().parents[1]
    url = input("HTTPS origin: ").strip().rstrip("/")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.password
        or "?" in url
        or "#" in url
        or "\\" in url
        or any(ord(char) <= 32 or ord(char) >= 127 for char in url)
    ):
        raise SystemExit("Expected an HTTPS origin without path, credentials or query")
    try:
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError
    except ValueError:
        raise SystemExit("Invalid port") from None
    key_id = input("Watch key ID: ").strip()
    binding = input("List binding ID: ").strip()
    secret = getpass.getpass("Scoped watch secret (hidden): ")
    if not key_id or not binding or not secret:
        raise SystemExit("All four settings are required")
    if any(ord(c) <= 32 or ord(c) >= 127 for c in key_id + secret):
        raise SystemExit("Key ID and secret must be printable ASCII without spaces")
    if len(key_id) > 256 or len(binding) > 256 or len(secret) > 1024 or len(url) > 512:
        raise SystemExit("Setting exceeds device limits")
    os.umask(0o077)
    private = root / "private"
    settings = private / "resources" / "settings"
    settings.mkdir(parents=True, exist_ok=True)
    properties = ET.Element("properties")
    for name, value in (
        ("baseUrl", url),
        ("keyId", key_id),
        ("bindingId", binding),
        ("watchKey", secret),
    ):
        ET.SubElement(properties, "property", id=name, type="string").text = value
    ET.ElementTree(properties).write(
        settings / "properties.xml", encoding="utf-8", xml_declaration=True
    )
    (private / "provisioned.jungle").write_text(
        "project.manifest = ../manifest.xml\n"
        "base.sourcePath = ../source\n"
        "base.resourcePath = ../resources/strings;../resources/drawables;resources\n",
        encoding="ascii",
    )
    print("Private provisioning created under garmin/private (gitignored).")
    print(
        "Build with PRIVATE_BUILD=1. The source and resulting PRG contain the secret."
    )


if __name__ == "__main__":
    main()
