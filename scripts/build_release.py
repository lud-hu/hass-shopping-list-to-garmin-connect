#!/usr/bin/env python3
"""Build public releases. Usage: CIQ_SDK_HOME=... DEVELOPER_KEY=... python3 scripts/build_release.py.

MONKEYC may select an explicit compiler instead. No PATH fallback is used.
SDK 9.x IQ files are 7-Zip archives; inspection uses Java 11+ and the SDK's
bundled archive library, not a Python dependency. Nothing reads the signing key
except monkeyc. Publication uses atomic file replacements, SHA256SUMS last;
this is not a crash-atomic transaction across all four filenames.
"""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile


ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "garmin_shopping_list_bridge"
APP_ID = "91f377b3216c4a43b4bc635dd1058d72"
NS = {"iq": "http://www.garmin.com/xml/connectiq"}
# SDK 9.3.1 exports hardware part numbers instead of source device IDs.
PRODUCTS = {
    "d2mach2pro": ("006-B5056-00",),
    "fenix843mm": ("006-B4534-00",),
    "fenix847mm": ("006-B4536-00", "006-B4775-00"),
    "fenix8pro47mm": ("006-B4631-00",),
    "fenix943mm": ("006-B5133-00",),
    "fenix947mm": ("006-B5134-00",),
    "fenix9pro43mm": ("006-B4952-00",),
    "fenix9pro47mm": ("006-B4953-00",),
    "fenix9pro51mm": ("006-B4954-00",),
    "fenixe": ("006-B4666-00",),
    "fr170": ("006-B4815-00",),
    "fr170m": ("006-B4814-00",),
    "fr57042mm": ("006-B4574-00",),
    "fr57047mm": ("006-B4570-00",),
    "fr70": ("006-B4916-00", "006-B5214-00"),
    "fr965": ("006-B4315-00",),
    "fr970": ("006-B4565-00",),
    "instinct3amoled45mm": ("006-B4586-00",),
    "instinct3amoled50mm": ("006-B4587-00",),
    "instinctcrossoveramoled": ("006-B4678-00",),
    "marq3": ("006-B5000-00",),
}
PROPERTIES = {"baseUrl", "keyId", "watchKey", "bindingId"}
RUNTIME = ("__init__.py", "api.py", "config_flow.py", "const.py", "runtime.py")
LIMIT = 64 * 1024 * 1024
SOURCE_LIMIT = 4 * 1024 * 1024

# Convert only inside staging, never extract archive-controlled filesystem paths.
IQ_READER = r"""
import java.io.*;
import java.util.zip.*;
import org.apache.commons.compress.archivers.sevenz.*;
class InspectIq {
    public static void main(String[] args) throws Exception {
        try (SevenZFile input = SevenZFile.builder().setFile(new File(args[0])).get();
             ZipOutputStream output = new ZipOutputStream(new FileOutputStream(args[1]))) {
            SevenZArchiveEntry entry;
            byte[] buffer = new byte[8192];
            long total = 0;
            int count = 0;
            while ((entry = input.getNextEntry()) != null) {
                if (++count > 256 || entry.getSize() < 0 || entry.getSize() > 67108864)
                    throw new IOException("IQ entry limit exceeded");
                if (entry.isDirectory()) continue;
                output.putNextEntry(new ZipEntry(entry.getName()));
                int n;
                while ((n = input.read(buffer)) != -1) {
                    total += n;
                    if (total > 67108864) throw new IOException("IQ size limit exceeded");
                    output.write(buffer, 0, n);
                }
                output.closeEntry();
            }
        }
    }
}
"""


def read_source(root, relative):
    path = root / relative
    if any(p.is_symlink() for p in (path, *path.parents) if p != root.parent):
        raise ValueError(f"Symlink not allowed: {relative}")
    if not path.is_file() or not 0 < path.stat().st_size <= SOURCE_LIMIT:
        raise ValueError(f"Missing, empty or oversized source: {relative}")
    return path.read_bytes()


def check_manifest(data, packaged=False):
    manifest = ET.fromstring(data)
    apps = manifest.findall("iq:application", NS)
    if len(apps) != 1:
        raise ValueError("Expected one Garmin application")
    app = apps[0]
    # SDK exports omit minApiLevel; the copied source manifest is checked first.
    allowed_api_levels = (None, "3.2.0") if packaged else ("3.2.0",)
    if (
        app.get("id") != APP_ID
        or app.get("type") != "watch-app"
        or app.get("minApiLevel") not in allowed_api_levels
    ):
        raise ValueError(
            "Unexpected Garmin identity, type or minimum API: "
            f"{app.get('id')}, {app.get('type')}, {app.get('minApiLevel')}"
        )
    permissions = app.findall("iq:permissions/iq:uses-permission", NS)
    if [p.get("id") for p in permissions] != ["Communications"]:
        raise ValueError("Public release requires only Communications permission")
    products = app.findall("iq:products/iq:product", NS)
    if packaged:
        parts = [p.get("partNumber") for p in products]
        expected = {part for variants in PRODUCTS.values() for part in variants}
        if len(parts) != len(expected) or set(parts) != expected or any(
            p.get("id") is not None for p in products
        ):
            raise ValueError("IQ must contain each supported hardware part exactly once")
    else:
        ids = [p.get("id") for p in products]
        if len(ids) != len(PRODUCTS) or set(ids) != set(PRODUCTS):
            raise ValueError("Public manifest must list each supported Garmin device exactly once")
        if app.get("name") != "@Strings.AppName":
            raise ValueError("Manifest must use Strings.AppName")
    return products


def check_defaults(data):
    properties = ET.fromstring(data)
    if (
        properties.tag != "properties"
        or len(properties) != len(PROPERTIES)
        or {p.get("id") for p in properties} != PROPERTIES
        or any(
            p.tag != "property"
            or p.get("type") != "string"
            or len(p)
            or (p.text or "") != ""
            for p in properties
        )
    ):
        raise ValueError("Public provisioning properties must all be empty strings")


def check_settings(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in PROPERTIES or key in {"default", "defaultValue"}:
                if item not in ("", None):
                    raise ValueError("IQ contains nonempty provisioning defaults")
            if key == "value" and (
                value.get("id") in PROPERTIES or value.get("key") in PROPERTIES
            ):
                if item not in ("", None):
                    raise ValueError("IQ contains provisioned settings")
            check_settings(item)
    elif isinstance(value, list):
        for item in value:
            check_settings(item)


def check_product_settings(data):
    check_settings(data)
    fields = data.get("settings") if isinstance(data, dict) else None
    if not isinstance(fields, list):
        raise ValueError("Invalid IQ product settings")
    seen = set()
    for field in fields:
        if not isinstance(field, dict) or not isinstance(field.get("key"), str):
            raise ValueError("Invalid IQ settings field")
        key = field["key"]
        if key in PROPERTIES:
            if key in seen or field.get("defaultValue") != "":
                raise ValueError("Invalid IQ provisioning field")
            seen.add(key)
    if seen != PROPERTIES:
        raise ValueError("Incomplete IQ provisioning settings")


def check_prg(data):
    # The same two big-endian sentinels accepted by Garmin's IqPackager.
    if not 128 <= len(data) <= LIMIT or data[:4] not in (
        b"\xd0\x00\xd0\x00",
        b"\xd0\x00\xd0\x0d",
    ):
        raise ValueError("Missing or invalid Garmin PRG artifact")


def check_iq(path, compiler, sdk_home):
    if (
        not path.is_file()
        or path.is_symlink()
        or not 128 <= path.stat().st_size <= LIMIT
    ):
        raise ValueError("Missing or invalid IQ artifact")
    archive_path = path
    with path.open("rb") as stream:
        magic = stream.read(6)
    if magic == b"7z\xbc\xaf\x27\x1c":
        jar = (
            Path(sdk_home) / "bin" if sdk_home else Path(compiler).parent
        ) / "monkeybrains.jar"
        java = shutil.which("java")
        if not jar.is_file() or not java:
            raise ValueError(
                "IQ inspection requires Java 11+ and SDK bin/monkeybrains.jar"
            )
        helper = path.parent / "InspectIq.java"
        helper.write_text(IQ_READER, encoding="ascii")
        archive_path = path.parent / "inspect-iq.zip"
        subprocess.run(
            [java, "--class-path", str(jar), str(helper), str(path), str(archive_path)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    elif magic[:4] != b"PK\x03\x04":
        raise ValueError("IQ is not a ZIP or 7-Zip container")
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries if not entry.is_dir()]
        if (
            len(entries) > 256
            or len(names) != len(set(names))
            or sum(e.file_size for e in entries) > LIMIT
        ):
            raise ValueError("Invalid IQ archive size or duplicate entries")
        for entry in entries:
            name = PurePosixPath(entry.filename)
            if (
                name.is_absolute()
                or ".." in name.parts
                or "\\" in entry.filename
                or ":" in entry.filename
                or stat.S_ISLNK(entry.external_attr >> 16)
                or any(
                    re.search(
                        r"(?i)(private|preview|test|\.der$|\.pem$|\.pkcs8$|\.key$)", p
                    )
                    for p in name.parts
                )
            ):
                raise ValueError("Unsafe or private IQ entry")
        if (
            "manifest.xml" not in names
            or "dev_key.pub" not in names
            or not any(name in names for name in ("manifest.sig", "manifest.sig2"))
        ):
            raise ValueError("IQ lacks signed container metadata")
        products = check_manifest(archive.read("manifest.xml"), packaged=True)
        programs = {p.get("filename") for p in products}
        if None in programs or not programs or not programs.issubset(names):
            raise ValueError("IQ product programs are missing")
        allowed = {
            "manifest.xml",
            "dev_key.pub",
            "manifest.sig",
            "manifest.sig2",
        } | programs
        allowed.update(
            str(PurePosixPath(name).parent / "debug.xml") for name in programs
        )
        settings = {p.get("settings") for p in products}
        if None in settings or not settings.issubset(names):
            raise ValueError("IQ product settings are missing")
        allowed.update(settings)
        if not set(names).issubset(allowed):
            raise ValueError("Unexpected IQ container member")
        if not archive.read("dev_key.pub") or not any(
            archive.read(name)
            for name in ("manifest.sig", "manifest.sig2")
            if name in names
        ):
            raise ValueError("IQ signing metadata is empty")
        for name in names:
            data = archive.read(name)  # Reads every entry, checking CRCs as well.
            if name in programs:
                check_prg(data)
            elif name.endswith(".prg"):
                raise ValueError("Unreferenced IQ program")
            if name in settings:
                check_product_settings(json.loads(data))
            elif name.endswith(".json"):
                check_settings(json.loads(data))
            if name.endswith("properties.xml"):
                check_defaults(data)


def build_release(root=ROOT, environ=None):
    root = Path(root).resolve()
    env = dict(os.environ if environ is None else environ)
    if env.get("PRIVATE_BUILD") == "1" or env.get("TEST_BUILD") == "1":
        raise ValueError(
            "PRIVATE_BUILD=1 and TEST_BUILD=1 are forbidden for public releases"
        )
    version = read_source(root, "VERSION").decode("ascii").strip()
    if not re.fullmatch(
        r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version
    ):
        raise ValueError("VERSION must be a stable major.minor.patch version")
    component = Path("custom_components") / DOMAIN
    manifest = json.loads(read_source(root, component / "manifest.json"))
    if manifest.get("domain") != DOMAIN or manifest.get("version") != version:
        raise ValueError(
            "HA manifest version/domain must match VERSION and integration"
        )
    sdk_home = env.get("CIQ_SDK_HOME")
    requested = env.get("MONKEYC") or (
        str(Path(sdk_home) / "bin" / "monkeyc") if sdk_home else None
    )
    compiler = shutil.which(requested) if requested else None
    if not compiler:
        raise ValueError("Set CIQ_SDK_HOME or MONKEYC to an installed SDK compiler")
    compiler = str(Path(compiler).resolve())
    if not env.get("DEVELOPER_KEY"):
        raise ValueError("Set DEVELOPER_KEY to an external private DER key")
    key = Path(env["DEVELOPER_KEY"]).expanduser().absolute()
    resolved_key = key.resolve()
    if (
        resolved_key.is_relative_to(root)
        or key.is_relative_to(root)
        or any(p.is_symlink() for p in (key, *key.parents))
        or not key.is_file()
    ):
        raise ValueError("DEVELOPER_KEY must be a regular, external, non-symlink file")
    key_stat = key.stat()
    if (
        key_stat.st_mode & 0o077
        or not key_stat.st_mode & stat.S_IRUSR
        or key_stat.st_uid != os.getuid()
        or key_stat.st_nlink != 1
    ):
        raise ValueError(
            "DEVELOPER_KEY must be owner-readable, owner-only (chmod 600), and not hardlinked"
        )

    dist = root / "dist"
    if dist.is_symlink():
        raise ValueError("dist must not be a symlink")
    dist.mkdir(exist_ok=True)
    names = [
        f"HassShoppingList-{version}.iq",
        f"HassShoppingList-fr965-{version}.prg",
        f"garmin-shopping-list-bridge-{version}.zip",
        "SHA256SUMS",
    ]
    if any(
        (dist / name).is_symlink()
        or ((dist / name).exists() and not (dist / name).is_file())
        for name in names
    ):
        raise ValueError("Release destinations must be regular files, not symlinks")
    with tempfile.TemporaryDirectory(prefix=".release-", dir=dist) as temporary:
        stage = Path(temporary)
        project = stage / "garmin"
        project.mkdir()
        # Snapshot only production inputs so private/test resources cannot be selected,
        # and validation and compilation operate on precisely the same source bytes.
        inputs = [Path("monkey.jungle"), Path("manifest.xml")]
        for directory in ("source", "resources"):
            base = root / "garmin" / directory
            if base.is_symlink():
                raise ValueError("Garmin production directories must not be symlinks")
            inputs.extend(
                p.relative_to(root / "garmin")
                for p in base.rglob("*")
                if not p.is_dir()
            )
            if any(p.is_symlink() for p in base.rglob("*")):
                raise ValueError("Garmin production inputs must not be symlinks")
        total = 0
        for relative in inputs:
            if relative.suffix.lower() not in {
                ".jungle",
                ".xml",
                ".mc",
                ".png",
                ".svg",
                ".fnt",
                ".ttf",
            }:
                raise ValueError(f"Unexpected Garmin production input: {relative}")
            if any(re.search(r"(?i)(private|preview|test)", p) for p in relative.parts):
                raise ValueError("Private, preview or test production input")
            data = read_source(root, Path("garmin") / relative)
            total += len(data)
            if total > LIMIT:
                raise ValueError("Garmin production inputs exceed size limit")
            target = project / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        jungle = (project / "monkey.jungle").read_text()
        lines = [
            line.strip()
            for line in jungle.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        if lines != [
            "project.manifest = manifest.xml",
            "base.sourcePath = source",
            "base.resourcePath = resources",
        ]:
            raise ValueError(
                "Release requires the production monkey.jungle without overrides"
            )
        check_manifest((project / "manifest.xml").read_bytes())
        strings = ET.parse(project / "resources/strings/strings.xml").getroot()
        if [s.text for s in strings.findall("string") if s.get("id") == "AppName"] != [
            "Hass Shopping List"
        ]:
            raise ValueError("Release AppName must be Hass Shopping List")
        for resource in (project / "resources").rglob("*.xml"):
            tree = ET.parse(resource).getroot()
            for properties in (
                [tree] if tree.tag == "properties" else tree.findall(".//properties")
            ):
                check_defaults(ET.tostring(properties))
        check_defaults((project / "resources/settings/properties.xml").read_bytes())

        files = [
            component / name
            for name in (
                *RUNTIME,
                "manifest.json",
                "strings.json",
                "translations/en.json",
                "brand/icon.png",
            )
        ]
        files.append(Path("LICENSE"))
        with zipfile.ZipFile(
            stage / names[2], "w", compression=zipfile.ZIP_DEFLATED
        ) as archive:
            for relative in sorted(files):
                data = read_source(root, relative)
                if (
                    relative == component / "manifest.json"
                    and json.loads(data) != manifest
                ):
                    raise ValueError("HA manifest changed during release")
                info = zipfile.ZipInfo(
                    relative.as_posix(), date_time=(1980, 1, 1, 0, 0, 0)
                )
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
        common = [compiler, "-f", "monkey.jungle", "-y", str(key), "-r", "-w"]
        subprocess.run(
            common + ["-d", "fr965", "-o", str(stage / names[1])],
            cwd=project,
            env=env,
            check=True,
        )
        prg = stage / names[1]
        if prg.is_symlink() or not prg.is_file() or prg.stat().st_size > LIMIT:
            raise ValueError("Compiler did not produce a fresh PRG")
        check_prg(prg.read_bytes())
        subprocess.run(
            common + ["-e", "-o", str(stage / names[0])],
            cwd=project,
            env=env,
            check=True,
        )
        check_iq(stage / names[0], compiler, sdk_home)
        (stage / names[3]).write_text(
            "".join(
                f"{hashlib.sha256((stage / name).read_bytes()).hexdigest()}  {name}\n"
                for name in names[:3]
            ),
            encoding="ascii",
        )

        backup = stage / "previous"
        backup.mkdir()
        for name in names:
            if (dist / name).exists():
                shutil.copyfile(dist / name, backup / name)
        published = []
        try:
            for name in names:
                os.replace(stage / name, dist / name)
                published.append(name)
        except OSError:
            for name in reversed(published):
                if (backup / name).exists():
                    os.replace(backup / name, dist / name)
                else:
                    (dist / name).unlink()
            raise
    return [dist / name for name in names]


def main():
    if len(sys.argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        outputs = build_release()
    except (
        OSError,
        ValueError,
        ET.ParseError,
        zipfile.BadZipFile,
        subprocess.CalledProcessError,
    ) as error:
        # Do not echo compiler command lines, logs, or provisioning values.
        message = (
            "Compiler or IQ inspection failed"
            if isinstance(error, subprocess.CalledProcessError)
            else str(error)
        )
        print(f"Release failed: {message}", file=sys.stderr)
        return 1
    for path in outputs:
        print(path.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
