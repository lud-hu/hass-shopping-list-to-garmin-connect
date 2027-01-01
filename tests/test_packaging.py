"""Check custom-repository metadata and credential-free distributed resources."""

import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "garmin_shopping_list_bridge"
COMPONENT = ROOT / "custom_components" / DOMAIN
REPOSITORY = "https://github.com/lud-hu/hass-shopping-list-to-garmin-connect"


class PackagingTests(unittest.TestCase):
    def test_private_build_does_not_replace_public_binary(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "scripts").mkdir()
            script = project / "scripts/build.sh"
            shutil.copy(ROOT / "garmin/scripts/build.sh", script)
            (project / "private").mkdir()
            (project / "private/provisioned.jungle").touch()
            compiler = project / "monkeyc"
            compiler.write_text(
                '#!/bin/sh\nwhile [ "$1" != -o ]; do shift; done\n'
                'printf "%s" "$PRIVATE_BUILD" > "$2"\n'
            )
            compiler.chmod(0o700)
            for mode in ("0", "1"):
                subprocess.run(
                    ["sh", script],
                    env={
                        "MONKEYC": str(compiler),
                        "DEVELOPER_KEY": str(compiler),
                        "PRIVATE_BUILD": mode,
                    },
                    check=True,
                )
            self.assertEqual((project / "bin/ShoppingList.prg").read_text(), "0")
            private = project / "private/bin/ShoppingList-private.prg"
            self.assertEqual(private.read_text(), "1")
            self.assertEqual(private.stat().st_mode & 0o077, 0)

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
