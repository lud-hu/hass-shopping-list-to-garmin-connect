"""Exercise public release builds without invoking Garmin or accessing real keys."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile


SPEC = importlib.util.spec_from_file_location(
    "build_release", Path(__file__).resolve().parents[1] / "scripts/build_release.py"
)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)
PRG = b"\xd0\x00\xd0\x00" + bytes(range(256)) * 4
PRODUCT_TAGS = "".join(f'<iq:product id="{device}"/>' for device in release.PRODUCTS)
MANIFEST = f"""<iq:manifest xmlns:iq="{release.NS['iq']}" version="3">
<iq:application id="{release.APP_ID}" type="watch-app" name="@Strings.AppName" minApiLevel="3.2.0">
<iq:products>{PRODUCT_TAGS}</iq:products>
<iq:permissions><iq:uses-permission id="Communications"/></iq:permissions>
</iq:application></iq:manifest>"""
DEFAULTS = (
    "<properties>"
    + "".join(
        f'<property id="{name}" type="string"></property>'
        for name in sorted(release.PROPERTIES)
    )
    + "</properties>"
)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.root = self.base / "repo"
        self.root.mkdir()
        self.write("VERSION", "1.0.0\n")
        self.write("LICENSE", "MIT License\nCopyright fixture\n")
        self.write(
            "garmin/monkey.jungle",
            "project.manifest = manifest.xml\nbase.sourcePath = source\nbase.resourcePath = resources\n",
        )
        self.write("garmin/manifest.xml", MANIFEST)
        self.write("garmin/source/App.mc", "class ShoppingApp {}")
        self.write(
            "garmin/resources/strings/strings.xml",
            '<strings><string id="AppName">Hass Shopping List</string></strings>',
        )
        self.write("garmin/resources/settings/properties.xml", DEFAULTS)
        self.component = Path("custom_components") / release.DOMAIN
        for name in release.RUNTIME:
            self.write(self.component / name, '"""Runtime fixture."""\n')
        self.write(
            self.component / "manifest.json",
            json.dumps({"domain": release.DOMAIN, "version": "1.0.0"}),
        )
        for name in ("strings.json", "translations/en.json"):
            self.write(self.component / name, "{}")
        self.write(self.component / "brand/icon.png", b"PNG fixture")
        # This is deliberately not key material. The mocked compiler never opens it.
        self.key = self.base / "signing-path-only.der"
        self.key.touch(mode=0o600)
        self.compiler = self.base / "sdk/bin/monkeyc"
        self.compiler.parent.mkdir(parents=True)
        self.compiler.touch(mode=0o700)
        self.env = {"MONKEYC": str(self.compiler), "DEVELOPER_KEY": str(self.key)}
        self.calls = []
        self.runner = patch.object(release.subprocess, "run", side_effect=self.compile)
        self.mock_run = self.runner.start()
        self.addCleanup(self.runner.stop)

    def write(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def iq(self, path, extra=None, manifest=None):
        tree = ET.fromstring(MANIFEST)
        tree.find("iq:application", release.NS).attrib.pop("minApiLevel")
        products = tree.find("iq:application/iq:products", release.NS)
        members = {}
        for product in list(products):
            device = product.get("id")
            products.remove(product)
            for part in release.PRODUCTS[device]:
                folder = "006-B4257-00" if device == "fr965" else part
                program = f"{folder}/HassShoppingList.prg"
                settings = f"{folder}/settings.json"
                ET.SubElement(products, f"{{{release.NS['iq']}}}product", {
                    "partNumber": part, "filename": program, "settings": settings,
                })
                members[program] = PRG
                members[settings] = json.dumps({"settings": [
                    {"key": key, "defaultValue": ""} for key in sorted(release.PROPERTIES)
                ]})
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in {
                "manifest.xml": manifest if manifest is not None else ET.tostring(tree),
                "manifest.sig2": b"signature fixture",
                "dev_key.pub": b"public metadata fixture",
                **members,
                **(extra or {}),
            }.items():
                if data is not None:
                    archive.writestr(name, data)

    def compile(self, command, **kwargs):
        self.calls.append((command, kwargs))
        output = Path(command[command.index("-o") + 1])
        self.assertFalse(output.exists(), "Compiler must always receive a fresh target")
        if "-e" in command:
            self.iq(output)
        else:
            output.write_bytes(PRG)
        return subprocess.CompletedProcess(command, 0)

    def build(self):
        return release.build_release(self.root, self.env)

    def assert_rejected(self, message=None):
        with self.assertRaises(
            (ValueError, OSError, ET.ParseError, zipfile.BadZipFile)
        ) as caught:
            self.build()
        if message:
            self.assertIn(message, str(caught.exception))
        self.assertFalse(self.mock_run.called)

    def test_public_outputs_commands_and_hashes(self):
        outputs = self.build()
        self.assertEqual(
            [p.name for p in outputs],
            [
                "HassShoppingList-1.0.0.iq",
                "HassShoppingList-fr965-1.0.0.prg",
                "garmin-shopping-list-bridge-1.0.0.zip",
                "SHA256SUMS",
            ],
        )
        self.assertEqual(len(self.calls), 2)
        for command, kwargs in self.calls:
            self.assertIn("-r", command)
            self.assertIn("-w", command)
            self.assertNotIn("-t", command)
            self.assertEqual(command[command.index("-f") + 1], "monkey.jungle")
            self.assertEqual(command[command.index("-y") + 1], str(self.key))
            self.assertEqual(kwargs["cwd"].parent.parent, self.root / "dist")
            self.assertTrue(kwargs["check"])
        self.assertIn("-d", self.calls[0][0])
        self.assertEqual(self.calls[0][0][self.calls[0][0].index("-d") + 1], "fr965")
        self.assertIn("-e", self.calls[1][0])
        self.assertNotIn("-d", self.calls[1][0])
        expected = "".join(
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
            for p in outputs[:3]
        )
        self.assertEqual(outputs[3].read_text(), expected)
        self.assertEqual(set((self.root / "dist").iterdir()), set(outputs))

    def test_ha_zip_is_explicit_runtime_only_and_licensed(self):
        for relative in (
            "tests/test_private.py",
            "__pycache__/api.pyc",
            "private/key.der",
            "developer_key.pem",
            "test_secret.py",
        ):
            self.write(self.component / relative, "excluded fixture")
        self.write(
            "garmin/private/resources/settings/properties.xml",
            "<properties>private fixture</properties>",
        )
        self.write("garmin/preview/manifest.xml", "preview fixture")
        outputs = self.build()
        with zipfile.ZipFile(outputs[2]) as archive:
            self.assertEqual(
                set(archive.namelist()),
                {
                    *(str(self.component / p) for p in release.RUNTIME),
                    *(
                        str(self.component / p)
                        for p in (
                            "manifest.json",
                            "strings.json",
                            "translations/en.json",
                            "brand/icon.png",
                        )
                    ),
                    "LICENSE",
                },
            )
            self.assertIsNone(archive.testzip())
            self.assertEqual(
                archive.read("LICENSE"), (self.root / "LICENSE").read_bytes()
            )

    def test_repeat_build_ha_zip_is_deterministic(self):
        first = self.build()[2].read_bytes()
        self.assertEqual(first, self.build()[2].read_bytes())

    def test_private_and_test_build_flags_fail_before_compilation(self):
        for flag in ("PRIVATE_BUILD", "TEST_BUILD"):
            with self.subTest(flag=flag):
                self.env[flag] = "1"
                self.assert_rejected("forbidden")
                del self.env[flag]

    def test_version_must_match_ha_manifest(self):
        self.write("VERSION", "1.1.1")
        self.assert_rejected("version/domain")

    def test_version_cannot_escape_output_directory_or_be_prerelease(self):
        for value in ("../1.1.0", "1.1.0/secret", "1.1.0-rc1", "01.1.0"):
            with self.subTest(value=value):
                self.write("VERSION", value)
                self.assert_rejected("stable")

    def test_nonempty_provisioning_fails(self):
        for name in release.PROPERTIES:
            with self.subTest(name=name):
                self.write(
                    "garmin/resources/settings/properties.xml",
                    DEFAULTS.replace(
                        f'id="{name}" type="string"></property>',
                        f'id="{name}" type="string">fixture</property>',
                    ),
                )
                self.assert_rejected("empty strings")

    def test_alternate_resource_cannot_override_empty_properties(self):
        self.write(
            "garmin/resources/override.xml",
            DEFAULTS.replace(
                'type="string"></property>', 'type="string">fixture</property>', 1
            ),
        )
        self.assert_rejected("empty strings")

    def test_test_source_cannot_be_in_production_tree(self):
        self.write("garmin/source/TestApp.mc", "class TestApp {}")
        self.assert_rejected("test production input")

    def test_jungle_overrides_and_test_sources_fail(self):
        self.write(
            "garmin/monkey.jungle",
            (self.root / "garmin/monkey.jungle").read_text()
            + "base.sourcePath = source;tests\n",
        )
        self.assert_rejected("without overrides")

    def test_manifest_identity_permissions_api_and_device_are_pinned(self):
        for original, replacement in (
            (release.APP_ID, "0" * 32),
            ("Communications", "Positioning"),
            ("fr965", "round_watch"),
            ("3.2.0", "4.0.0"),
        ):
            with self.subTest(replacement=replacement):
                self.write(
                    "garmin/manifest.xml", MANIFEST.replace(original, replacement)
                )
                self.assert_rejected()

    def test_app_name_is_pinned(self):
        self.write(
            "garmin/resources/strings/strings.xml",
            '<strings><string id="AppName">Preview</string></strings>',
        )
        self.assert_rejected("AppName")

    def test_compiler_requires_explicit_sdk_configuration(self):
        del self.env["MONKEYC"]
        self.assert_rejected("CIQ_SDK_HOME or MONKEYC")

    def test_sdk_home_selects_compiler(self):
        del self.env["MONKEYC"]
        self.env["CIQ_SDK_HOME"] = str(self.compiler.parent.parent)
        self.build()
        self.assertEqual(self.calls[0][0][0], str(self.compiler))

    def test_missing_key_fails(self):
        del self.env["DEVELOPER_KEY"]
        self.assert_rejected("DEVELOPER_KEY")

    def test_key_inside_repository_fails_without_reading_it(self):
        internal = self.root / "developer_key.der"
        internal.touch(mode=0o600)
        self.env["DEVELOPER_KEY"] = str(internal)
        self.assert_rejected("external")

    def test_key_permissions_symlink_and_hardlink_fail(self):
        self.key.chmod(0o644)
        self.assert_rejected("owner-only")
        self.key.chmod(0o600)
        link = self.base / "key-link.der"
        link.symlink_to(self.key)
        self.env["DEVELOPER_KEY"] = str(link)
        self.assert_rejected("non-symlink")
        link.unlink()
        os.link(self.key, link)
        self.env["DEVELOPER_KEY"] = str(self.key)
        self.assert_rejected("hardlinked")

    def test_source_symlink_rejected(self):
        path = self.root / self.component / "api.py"
        path.unlink()
        path.symlink_to(self.key)
        self.assert_rejected("Symlink")

    def test_garmin_resource_symlink_rejected(self):
        (self.root / "garmin/resources/linked").symlink_to(
            self.base, target_is_directory=True
        )
        self.assert_rejected("symlinks")

    def test_source_size_limit(self):
        with patch.object(release, "SOURCE_LIMIT", 10):
            self.assert_rejected("oversized")

    def test_missing_license_fails_before_compilation(self):
        (self.root / "LICENSE").unlink()
        self.assert_rejected("LICENSE")

    def test_dist_symlink_rejected(self):
        (self.root / "dist").symlink_to(self.base, target_is_directory=True)
        self.assert_rejected("dist")

    def test_output_symlink_rejected(self):
        (self.root / "dist").mkdir()
        (self.root / "dist/SHA256SUMS").symlink_to(self.key)
        self.assert_rejected("destinations")

    def test_zero_exit_missing_outputs_preserves_old_release(self):
        outputs = self.build()
        before = {p.name: p.read_bytes() for p in outputs}
        for missing_iq in (False, True):
            with self.subTest(missing_iq=missing_iq):

                def missing(command, **kwargs):
                    if missing_iq and "-e" not in command:
                        return self.compile(command, **kwargs)
                    return subprocess.CompletedProcess(command, 0)

                self.mock_run.side_effect = missing
                with self.assertRaisesRegex(ValueError, "PRG|IQ"):
                    self.build()
                self.assertEqual({p.name: p.read_bytes() for p in outputs}, before)
                self.assertFalse(list((self.root / "dist").glob(".release-*")))

    def test_compiler_failure_preserves_old_release(self):
        outputs = self.build()
        before = [p.read_bytes() for p in outputs]
        self.mock_run.side_effect = subprocess.CalledProcessError(1, ["fixture"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.build()
        self.assertEqual([p.read_bytes() for p in outputs], before)

    def test_invalid_prg_even_with_zero_exit(self):
        def invalid(command, **kwargs):
            Path(command[command.index("-o") + 1]).write_bytes(b"not a prg" * 100)
            return subprocess.CompletedProcess(command, 0)

        self.mock_run.side_effect = invalid
        with self.assertRaisesRegex(ValueError, "PRG"):
            self.build()
        self.assertEqual(list((self.root / "dist").iterdir()), [])

    def test_iq_metadata_and_container_validation(self):
        path = self.base / "fixture.iq"
        for data in (b"", b"garbage" * 100):
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                release.check_iq(path, str(self.compiler), None)
        self.iq(path)
        with zipfile.ZipFile(path) as archive:
            tree = ET.fromstring(archive.read("manifest.xml"))
        product = tree.find("iq:application/iq:products/iq:product", release.NS)
        product.attrib.pop("filename")
        self.iq(path, manifest=ET.tostring(tree))
        with self.assertRaisesRegex(ValueError, "programs"):
            release.check_iq(path, str(self.compiler), None)

    def test_iq_rejects_private_files_traversal_and_secrets(self):
        path = self.base / "fixture.iq"
        extras = [
            {name: "fixture"}
            for name in (
                "private/key.der",
                "developer_key.pem",
                "preview/app.prg",
                "tests/app.prg",
                "../escape",
                "/absolute",
                "dir\\escape",
            )
        ] + [
            {"extra/settings.json": json.dumps(value)}
            for value in (
                {"properties": {"watchKey": "fixture"}},
                {"settings": [{"key": "baseUrl", "value": "fixture"}]},
                {"settings": [{"defaultValue": "fixture"}]},
            )
        ]
        for extra in extras:
            with self.subTest(entry=list(extra)):
                self.iq(path, extra=extra)
                with self.assertRaises(ValueError):
                    release.check_iq(path, str(self.compiler), None)

    def test_iq_requires_settings_reference_and_file(self):
        path = self.base / "fixture.iq"
        self.iq(path)
        with zipfile.ZipFile(path) as archive:
            tree = ET.fromstring(archive.read("manifest.xml"))
        product = tree.find("iq:application/iq:products/iq:product", release.NS)
        missing = {product.attrib.pop("settings"): None}
        for manifest in (None, ET.tostring(tree)):
            with self.subTest(manifest=manifest):
                self.iq(path, extra=missing, manifest=manifest)
                with self.assertRaisesRegex(ValueError, "settings are missing"):
                    release.check_iq(path, str(self.compiler), None)

    def test_iq_requires_exact_hardware_set(self):
        path = self.base / "fixture.iq"
        for replacement in (None, "006-B4315-00", "006-B0000-00"):
            with self.subTest(replacement=replacement):
                self.iq(path)
                with zipfile.ZipFile(path) as archive:
                    tree = ET.fromstring(archive.read("manifest.xml"))
                products = tree.find("iq:application/iq:products", release.NS)
                if replacement is None:
                    products.remove(products[0])
                else:
                    products[0].set("partNumber", replacement)
                self.iq(path, manifest=ET.tostring(tree))
                with self.assertRaisesRegex(ValueError, "each supported hardware part"):
                    release.check_iq(path, str(self.compiler), None)

    def test_iq_requires_complete_empty_provisioning_fields(self):
        path = self.base / "fixture.iq"
        fields = [{"key": key, "defaultValue": ""} for key in release.PROPERTIES]
        for invalid in (
            fields[1:],
            fields + fields[:1],
            [{"key": fields[0]["key"]}] + fields[1:],
        ):
            with self.subTest(fields=invalid):
                data = json.dumps({"settings": invalid})
                self.iq(path, extra={"006-B4257-00/settings.json": data})
                with self.assertRaisesRegex(ValueError, "provisioning"):
                    release.check_iq(path, str(self.compiler), None)

    def test_iq_rejects_nonempty_defaults_in_referenced_settings(self):
        path = self.base / "fixture.iq"
        self.iq(
            path,
            extra={
                "006-B4257-00/settings.json": json.dumps(
                    {"settings": [{"key": "watchKey", "value": "fixture"}]}
                )
            },
        )
        with self.assertRaisesRegex(ValueError, "provisioned settings"):
            release.check_iq(path, str(self.compiler), None)

    def test_iq_inspection_does_not_read_signing_key(self):
        original_open = Path.open

        def guarded_open(path, *args, **kwargs):
            self.assertNotEqual(
                path, self.key, "Signing key must not be opened by Python"
            )
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", guarded_open):
            self.build()

    def test_sdk_7zip_container_is_inspected_without_rewriting_original(self):
        path = self.base / "fixture.iq"
        original = b"7z\xbc\xaf\x27\x1c" + b"fixture" * 100
        path.write_bytes(original)
        (self.compiler.parent / "monkeybrains.jar").touch()

        def convert(command, **kwargs):
            self.assertIn("--class-path", command)
            self.assertEqual(Path(command[-2]), path)
            self.iq(Path(command[-1]))
            return subprocess.CompletedProcess(command, 0)

        with patch.object(release.shutil, "which", return_value="/fixture/java"):
            self.mock_run.side_effect = convert
            release.check_iq(path, str(self.compiler), None)
        self.assertEqual(path.read_bytes(), original)

    def test_publish_failure_rolls_back_replaced_outputs(self):
        outputs = self.build()
        before = [p.read_bytes() for p in outputs]
        replace = os.replace

        def fail(source, target):
            if Path(source).name == outputs[2].name:
                raise OSError("publication fixture failure")
            return replace(source, target)

        with patch.object(release.os, "replace", side_effect=fail):
            with self.assertRaisesRegex(OSError, "publication"):
                self.build()
        self.assertEqual([p.read_bytes() for p in outputs], before)


@unittest.skipUnless(
    os.environ.get("RELEASE_TEST_SDK_HOME"), "optional SDK archive-reader smoke test"
)
class SdkArchiveTests(unittest.TestCase):
    def test_real_sdk_7zip_reader_with_synthetic_unsigned_container(self):
        sdk = Path(os.environ["RELEASE_TEST_SDK_HOME"])
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / "WriteIq.java"
            source.write_text(
                """
import java.io.*;
import org.apache.commons.compress.archivers.sevenz.*;
class WriteIq {
    public static void main(String[] args) throws Exception {
        try (SevenZOutputFile output = new SevenZOutputFile(new File(args[0]))) {
            SevenZArchiveEntry entry = new SevenZArchiveEntry();
            entry.setName("manifest.xml");
            output.putArchiveEntry(entry);
            output.write("<manifest>synthetic unsigned test container</manifest>".getBytes("UTF-8"));
            output.closeArchiveEntry();
        }
    }
}
""",
                encoding="ascii",
            )
            path = directory / "synthetic.iq"
            subprocess.run(
                [
                    "java",
                    "--class-path",
                    str(sdk / "bin/monkeybrains.jar"),
                    str(source),
                    str(path),
                ],
                check=True,
                capture_output=True,
            )
            before = path.read_bytes()
            self.assertGreaterEqual(len(before), 128)
            with self.assertRaisesRegex(ValueError, "signed container metadata"):
                release.check_iq(path, str(sdk / "bin/monkeyc"), str(sdk))
            self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
