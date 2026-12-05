#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MaaEnd 应用更新（macOS DMG 整包替换）测试。"""

import plistlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import maa_notify as mn  # noqa: E402


def make_app(root: Path, version: str) -> Path:
    app = root / "MaaEnd.app"
    (app / "Contents").mkdir(parents=True, exist_ok=True)
    (app / "Contents/Info.plist").write_bytes(
        plistlib.dumps({"CFBundleShortVersionString": version})
    )
    return app


class UpdateHelpers(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cache = self.root / "cache"
        self.cache.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_version_key_ordering(self):
        self.assertGreater(mn.version_key("3.10.0"), mn.version_key("3.9.9"))
        self.assertEqual(mn.version_key("v3.4.0"), (3, 4, 0))
        self.assertEqual(mn.version_key(""), ())

    def test_dmg_name_pattern(self):
        match = mn.MAAEND_UPDATE_DMG_RE.match("MaaEnd-macos-aarch64-v3.4.0.dmg")
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "3.4.0")
        self.assertIsNone(
            mn.MAAEND_UPDATE_DMG_RE.match("MaaEnd-macos-aarch64-v3.4.0.dmg.part")
        )

    def test_app_version_strips_prefix(self):
        app = make_app(self.root, "v3.4.0")
        self.assertEqual(mn.maaend_app_version(app), "3.4.0")
        self.assertEqual(mn.maaend_app_version(self.root / "missing.app"), "")

    def test_cached_updates_sorted(self):
        for name in (
            "MaaEnd-macos-aarch64-v3.10.0.dmg",
            "MaaEnd-macos-aarch64-v3.9.0.dmg",
            "random.dmg",
        ):
            (self.cache / name).write_bytes(b"x")
        versions = [item["version"] for item in mn.maaend_cached_updates(self.cache)]
        self.assertEqual(versions, ["3.9.0", "3.10.0"])

    def test_pending_none_when_same_version(self):
        app = make_app(self.root, "3.4.0")
        (self.cache / "MaaEnd-macos-aarch64-v3.4.0.dmg").write_bytes(b"x")
        cfg = {"maaend": {"app_path": str(app), "update_cache_dir": str(self.cache)}}
        self.assertIsNone(mn.find_pending_maaend_update(cfg))

    def test_pending_picks_newest(self):
        app = make_app(self.root, "3.3.0")
        (self.cache / "MaaEnd-macos-aarch64-v3.4.0.dmg").write_bytes(b"x")
        (self.cache / "MaaEnd-macos-aarch64-v3.5.0.dmg").write_bytes(b"x")
        cfg = {"maaend": {"app_path": str(app), "update_cache_dir": str(self.cache)}}
        pending = mn.find_pending_maaend_update(cfg)
        self.assertIsNotNone(pending)
        self.assertEqual(pending["version"], "3.5.0")
        self.assertEqual(pending["installed"], "3.3.0")

    def test_install_dry_run_is_noop(self):
        app = make_app(self.root, "3.3.0")
        dmg = self.cache / "MaaEnd-macos-aarch64-v3.4.0.dmg"
        dmg.write_bytes(b"x")
        pending = {
            "path": dmg,
            "version": "3.4.0",
            "installed": "3.3.0",
            "app": app,
        }
        result = mn.install_maaend_update(pending, dry_run=True)
        self.assertFalse(result["installed"])
        self.assertEqual(result["error"], "dry-run")
        self.assertEqual(mn.maaend_app_version(app), "3.3.0")


if __name__ == "__main__":
    unittest.main()
