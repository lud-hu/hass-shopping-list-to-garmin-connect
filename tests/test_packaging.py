"""Check custom-repository metadata and credential-free distributed resources."""

import json
from pathlib import Path
import struct
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "garmin_shopping_list_bridge"
COMPONENT = ROOT / "custom_components" / DOMAIN
REPOSITORY = "https://github.com/lud-hu/hass-shopping-list-to-garmin-connect"


class PackagingTests(unittest.TestCase):
    def test_single_integration_layout(self):
        integrations = [
            path.name
            for path in (ROOT / "custom_components").iterdir()
            if path.is_dir() and (path / "manifest.json").is_file()
        ]
        self.assertEqual(integrations, [DOMAIN])
        self.assertTrue((COMPONENT / "__init__.py").is_file())

    def test_repository_metadata(self):
        manifest = json.loads((COMPONENT / "manifest.json").read_text())
        hacs = json.loads((ROOT / "hacs.json").read_text())
        self.assertEqual(manifest["domain"], DOMAIN)
        self.assertEqual(manifest["documentation"], REPOSITORY + "#readme")
        self.assertEqual(manifest["issue_tracker"], REPOSITORY + "/issues")
        self.assertEqual(manifest["codeowners"], ["@lud-hu"])
        self.assertTrue(manifest["version"])
        self.assertEqual(hacs["name"], manifest["name"])
        self.assertEqual(hacs["homeassistant"], "2025.1.0")
        self.assertFalse(hacs.get("content_in_root", False))

    def test_brand_icon(self):
        data = (COMPONENT / "brand" / "icon.png").read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(data[12:16], b"IHDR")
        self.assertEqual(struct.unpack(">II", data[16:24]), (256, 256))
        self.assertEqual(data[25], 6)  # RGBA, including a transparent background.

    def test_distributed_watch_defaults_have_no_credentials(self):
        properties = ET.parse(
            ROOT / "garmin" / "resources" / "settings" / "properties.xml"
        ).getroot()
        values = {item.attrib["id"]: item.text or "" for item in properties}
        self.assertEqual(
            values, {"baseUrl": "", "keyId": "", "watchKey": "", "bindingId": ""}
        )

    def test_release_version_name_license_and_privacy(self):
        version = (ROOT / "VERSION").read_text().strip()
        manifest = json.loads((COMPONENT / "manifest.json").read_text())
        self.assertEqual(manifest["version"], version)
        strings = ET.parse(
            ROOT / "garmin" / "resources" / "strings" / "strings.xml"
        ).getroot()
        self.assertEqual(
            strings.find("string[@id='AppName']").text, "Hass Shopping List"
        )
        self.assertTrue((ROOT / "LICENSE").read_text().startswith("MIT License\n"))
        self.assertIn(
            "Hass Shopping List Privacy Policy", (ROOT / "PRIVACY.md").read_text()
        )
        self.assertTrue((ROOT / "docs" / "API.md").is_file())


if __name__ == "__main__":
    unittest.main()
