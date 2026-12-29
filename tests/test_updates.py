#!/usr/bin/env python3
"""Offline updater and content-identity regressions using synthetic artifacts."""
import hashlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build
from managed_resources import managed_resources, winpeas_regex_compatibility
from update_tools import OfficialClient, archive_member, digest, safe_target, update
import release_inputs


def fake_managed_pe(body):
    data = bytearray(0x2200)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3c, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", data, 0x86, 1)
    struct.pack_into("<H", data, 0x94, 224)
    optional = 0x98
    struct.pack_into("<H", data, optional, 0x10b)
    struct.pack_into("<II", data, optional + 96 + 14 * 8, 0x2000, 72)
    struct.pack_into("<IIII", data, optional + 224 + 8, 0x2000, 0x2000, 0x2000, 0x200)
    struct.pack_into("<II", data, 0x200 + 24, 0x2100, 4 + len(body))
    struct.pack_into("<I", data, 0x300, len(body))
    data[0x304:0x304 + len(body)] = body
    return bytes(data)


class FakeClient:
    def __init__(self, payload=b"new fixture"):
        self.payload = payload

    def metadata(self, url):
        return {"tag_name": "v2", "assets": [{"name": "fixture.exe", "browser_download_url": "https://github.com/example/project/releases/download/v2/fixture.exe", "digest": "sha256:" + digest(self.payload), "size": len(self.payload)}]}

    def asset(self, asset):
        return self.payload, "upstream-sha256"


class Updates(unittest.TestCase):
    def test_resource_compatibility(self):
        body = b"regular_expresions:\n  regex: '(?P<alg>fixture)'\n"
        original = fake_managed_pe(body)
        fixed, report = winpeas_regex_compatibility(original)
        self.assertEqual(report["python_named_groups"], 1)
        self.assertEqual(len(fixed), len(original))
        self.assertEqual(fixed[:0x304], original[:0x304])
        self.assertNotIn(b"(?P<", managed_resources(fixed)[0][1])
        self.assertEqual(winpeas_regex_compatibility(fixed)[0], fixed)
        signed = bytearray(original)
        struct.pack_into("<II", signed, 0x98 + 96 + 4 * 8, 0x2000, 100)
        with self.assertRaises(ValueError):
            winpeas_regex_compatibility(bytes(signed))
        signed = bytearray(original)
        struct.pack_into("<I", signed, 0x200 + 16, 8)
        with self.assertRaises(ValueError):
            winpeas_regex_compatibility(bytes(signed))
        with self.assertRaises(ValueError):
            managed_resources(original[:0x310])
        with self.assertRaises(ValueError):
            winpeas_regex_compatibility(b"not an executable")

    def test_cached_asset_verification_and_changed_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            client = OfficialClient(Path(temp))
            calls = []
            client.fetch = lambda url, api=False: calls.append(url) or b"fixture"
            asset = {"id": 1, "name": "fixture", "size": 7, "browser_download_url": "https://github.com/example/project/releases/download/v1/fixture", "digest": "sha256:" + digest(b"fixture")}
            self.assertEqual(client.asset(asset)[0], b"fixture")
            client.asset(asset)
            self.assertEqual(len(calls), 1)
            cached = next(Path(temp).glob("*.asset"))
            cached.write_bytes(b"corrupt")
            client.asset(asset)
            self.assertEqual(len(calls), 2)
            asset["id"] = 2
            client.asset(asset)
            self.assertEqual(len(calls), 3)
            bad = dict(asset, digest="sha256:" + "0" * 64)
            with self.assertRaises(ValueError):
                client.asset(bad)

    def test_metadata_ttl_and_refresh(self):
        with tempfile.TemporaryDirectory() as temp:
            client = OfficialClient(Path(temp))
            calls = []
            client.fetch = lambda url, api=False: calls.append(url) or b'{"version":"fixture"}'
            url = "https://api.github.com/repos/example/project/releases/latest"
            client.metadata(url); client.metadata(url)
            self.assertEqual(len(calls), 1)
            client.refresh = True
            client.metadata(url)
            self.assertEqual(len(calls), 2)

    def test_update_backups_and_unavailable_retention(self):
        registry = {"tools": [{"id": "fixture", "commands": ["oscp-fixture"], "kind": "release", "repo": "example/project", "assets": [{"pattern": "^fixture\\.exe$", "targets": ["fixture.exe"]}]}]}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "fixture.exe").write_bytes(b"old fixture")
            report, failures = update(root, registry, FakeClient())
            self.assertFalse(failures)
            self.assertEqual(report["tools"]["fixture"]["version"], "v2")
            self.assertTrue(list((root / ".upstream-backups").glob("*")))
            client = FakeClient()
            def unavailable(url):
                raise OSError("offline fixture")
            client.metadata = unavailable
            for _ in range(2):
                report, failures = update(root, registry, client)
                self.assertEqual(failures, ["fixture"])
                self.assertEqual((root / "fixture.exe").read_bytes(), b"new fixture")
                self.assertEqual(report["tools"]["fixture"]["previous"]["status"], "resolved")
                self.assertNotIn("previous", report["tools"]["fixture"]["previous"])

    def test_paths_archive_selection_and_stage_invalidation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path in ("../outside", "/absolute", "a\\b"):
                with self.assertRaises(ValueError):
                    safe_target(root, path)
            source = root / "fixture"
            source.write_bytes(b"same size A")
            first = build.stage_suffix("1", {"fixture": source})
            self.assertEqual(first, build.stage_suffix("1", {"fixture": source}))
            source.write_bytes(b"same size B")
            self.assertNotEqual(first, build.stage_suffix("1", {"fixture": source}))
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as package:
            package.writestr("x64/fixture.exe", b"fixture")
        self.assertEqual(archive_member(data.getvalue(), "fixture.zip", "x64/fixture.exe"), b"fixture")
        with self.assertRaises(ValueError):
            archive_member(data.getvalue(), "fixture.zip", "missing.exe")

    def test_every_target_tool_has_an_explicit_update_status(self):
        registry = json.loads((ROOT / "upstream-tools.json").read_text())
        commands = {name for tool in registry["tools"] for name in tool["commands"]}
        expected = {name for name, _ in build.WIN_COMMANDS[:16] + build.LINUX_COMMANDS[:-2] + build.SIFT_COMMANDS[:1]}
        self.assertEqual(commands, expected)

    def test_input_bundle_and_zip_preservation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, restored = root / "source", root / "restored"
            for name, path in release_inputs.sources(source).items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'{"tools":{},"checked_at_utc":"fixture"}' if name.endswith(".json") else b"harmless input fixture")
            package = root / "inputs.tar.gz"
            release_inputs.pack(source, package)
            with patch("release_inputs.subprocess.run") as verify:
                release_inputs.unpack(package, restored, root / "public-key")
                self.assertEqual(verify.call_args.args[0][:2], ["minisign", "-V"])
            self.assertEqual(release_inputs.fingerprint(source), release_inputs.fingerprint(restored))
            for name in ("windows-oscp-kit.zip", "linux-oscp-kit.zip"):
                with zipfile.ZipFile(source / name, "w") as archive:
                    archive.writestr("unrelated.txt", "preserve")
            release_inputs.refresh_zips(source, root / "backups")
            self.assertEqual(len(list((root / "backups").glob("*.zip"))), 2)
            for name in ("windows-oscp-kit.zip", "linux-oscp-kit.zip"):
                with zipfile.ZipFile(source / name) as archive:
                    self.assertEqual(archive.read("unrelated.txt"), b"preserve")
                    self.assertIn("tool-versions.json", archive.namelist())


if __name__ == "__main__":
    unittest.main()
