# Copyright 2026 Synergistic Solutions Unlimited LLC
# SPDX-License-Identifier: Apache-2.0
import contextlib
import io
import json
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import entitlement_check  # noqa: E402
import icon_check  # noqa: E402
import keychain_prompt_guard  # noqa: E402
import metadata_lint  # noqa: E402


def call(main, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([str(a) for a in args])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue() + err.getvalue()


class TempCase(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.dir = Path(holder.name)

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class MetadataLint(TempCase):
    def rules(self, config=None, **record):
        return {(f["rule"], f["level"]) for f in metadata_lint.lint(record, config)}

    def test_flagged(self):
        for field, text, rule, level in [
            ("promotionalText", "Fun for ages 17+.", "AGE-LABEL", "error"),
            ("description", "Also on Android.", "OTHER-PLATFORM", "error"),
            ("whatsNew", "TODO: write this", "PLACEHOLDER", "error"),
            ("description", "Welcome to {{app}}", "TEMPLATE", "error"),
            ("description", "Welcome to [App Name]", "TEMPLATE", "error"),
            ("description", "Only $2 today", "PRICE", "warning"),
            ("keywords", "timer,free", "PRICE", "warning"),
            ("subtitle", "The best timer", "SUPERLATIVE", "warning"),
            ("name", "n" * 31, "LENGTH", "error"),
            ("promotionalText", "p" * 171, "LENGTH", "error"),
            ("description", "d" * 4001, "LENGTH", "error"),
            ("keywords", "\u00e9" * 51, "LENGTH", "error"),
            ("keywords", "timer,Timer", "DUPLICATE-KEYWORD", "warning"),
        ]:
            with self.subTest(text=text[:30]):
                self.assertIn((rule, level), self.rules(**{field: text}))
        self.assertIn(("KEYWORD-IN-NAME", "warning"), self.rules(name="Example Timer", keywords="timer,cooking"))

    def test_clean(self):
        for field, text in [
            ("description", "Invite 4+ players to a round."),
            ("description", "Works hands-free in the kitchen."),
            ("name", "n" * 30),
            ("keywords", "k" * 100),
            ("description", "Shows the androids in the story."),
            ("supportUrl", "https://example.com/help"),
        ]:
            with self.subTest(text=text[:30]):
                self.assertEqual(self.rules(**{field: text}), set())

    def test_config(self):
        config = {"blocked_terms": ["guaranteed"], "blocked_keywords": ["rival"], "disabled_rules": ["PRICE"]}
        self.assertEqual(self.rules(config, description="Guaranteed! $5"), {("BLOCKED-TERM", "error")})
        self.assertEqual(self.rules(config, keywords="rival"), {("BLOCKED-KEYWORD", "error")})
        self.assertEqual(self.rules(config, description="Has no rival"), set())

    def test_command_line(self):
        examples = ROOT / "examples"
        clean = examples / "listing.json"
        self.assertEqual(call(metadata_lint.main, clean, "--config", examples / "metadata-lint.json")[0], 0)
        bad = self.write("bad.json", '{"en-US": {"description": "TBD"}}')
        code, out = call(metadata_lint.main, bad, "--json")
        self.assertEqual((code, json.loads(out)[0]["rule"]), (1, "PLACEHOLDER"))
        for text in ("{", "[]", '{"en-US": {"descripton": "typo"}}'):
            self.assertEqual(call(metadata_lint.main, self.write("x.json", text))[0], 2)
        self.assertEqual(call(metadata_lint.main, clean, "--config", self.write("c.json", '{"typo": []}'))[0], 2)


def png(path, width, height=None, alpha=False, profile=True):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    height = height or width
    row = b"\0" * (1 + width * (4 if alpha else 3))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(icon_check.SIGNATURE
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6 if alpha else 2, 0, 0, 0))
                     + (chunk(b"sRGB", b"\0") if profile else b"")
                     + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b""))
    return path


class IconCheck(TempCase):
    def iconset(self, images, name="App.appiconset"):
        self.write(name + "/Contents.json", json.dumps({"images": images}))
        return self.dir / name

    def test_single_png(self):
        good = png(self.dir / "a.png", 1024)
        self.assertEqual(call(icon_check.main, "--store-icon", good)[0], 0)
        for path, words in [
            (png(self.dir / "b.png", 1024, alpha=True), "alpha channel"),
            (png(self.dir / "c.png", 512), "expected 1024x1024"),
            (self.write("d.png", "not a png"), "cannot read"),
            (self.dir / "missing.png", "cannot read"),
        ]:
            code, out = call(icon_check.main, "--store-icon", path)
            self.assertEqual(code, 1, out)
            self.assertIn(words, out)

    def test_plain_png(self):
        self.assertEqual(call(icon_check.main, png(self.dir / "a.png", 64, alpha=True))[0], 0)
        self.assertEqual(call(icon_check.main, png(self.dir / "b.png", 64, 32))[0], 1)
        code, out = call(icon_check.main, png(self.dir / "c.png", 64, profile=False))
        self.assertEqual(code, 0)
        self.assertIn("no colour profile", out)

    def test_cut_off_png(self):
        path = png(self.dir / "a.png", 64)
        path.write_bytes(path.read_bytes()[:20])
        self.assertEqual(call(icon_check.main, path)[0], 1)

    def test_appiconset(self):
        store = {"idiom": "universal", "platform": "ios", "size": "1024x1024", "filename": "a.png"}
        dark = dict(store, filename="dark.png", appearances=[{"appearance": "luminosity", "value": "dark"}])
        folder = self.iconset([store, dark])
        png(folder / "a.png", 1024)
        png(folder / "dark.png", 1024, alpha=True)
        self.assertEqual(call(icon_check.main, folder), (0, call(icon_check.main, folder)[1]))
        png(folder / "a.png", 1024, alpha=True)
        self.assertEqual(call(icon_check.main, folder)[0], 1)
        os.remove(folder / "a.png")
        self.assertIn("missing", call(icon_check.main, folder)[1])

    def test_appiconset_scale_and_store_icon(self):
        folder = self.iconset([{"idiom": "iphone", "size": "60x60", "scale": "3x", "filename": "a.png"}])
        png(folder / "a.png", 180)
        code, out = call(icon_check.main, folder)
        self.assertEqual(code, 1)
        self.assertIn("no 1024x1024 store icon", out)
        self.assertNotIn("expected", out)

    def test_iconset(self):
        folder = self.dir / "App.iconset"
        for points in (16, 32, 128, 256, 512):
            png(folder / ("icon_%dx%d.png" % (points, points)), points)
            png(folder / ("icon_%dx%d@2x.png" % (points, points)), points * 2)
        self.assertEqual(call(icon_check.main, folder)[0], 0)
        os.remove(folder / "icon_16x16.png")
        self.assertEqual(call(icon_check.main, folder)[0], 1)


POLICY = {"default": ["com.apple.security.app-sandbox"], "must_be_false": ["get-task-allow"],
          "apps": {"com.example.timer": ["com.apple.security.network.client"]}}


class EntitlementPolicy(TempCase):
    def test_violations(self):
        def keys(entitlements, identifier="com.example.timer"):
            return [k for k, _ in entitlement_check.violations(entitlements, identifier, POLICY)]
        network = {"com.apple.security.network.client": True}
        self.assertEqual(keys(network), [])
        self.assertEqual(keys(network, "com.example.other"), list(network))
        self.assertEqual(keys({"get-task-allow": False}), [])
        self.assertEqual(keys({"get-task-allow": True}), ["get-task-allow"])
        self.assertEqual(keys({"get-task-allow": "false"}), ["get-task-allow"])

    def test_policy_file(self):
        entitlement_check.load_policy(ROOT / "examples" / "entitlements.json")
        for text in ("{", "[]", '{"typo": []}', '{"default": "x"}', '{"apps": []}'):
            with self.assertRaises(entitlement_check.Problem):
                entitlement_check.load_policy(self.write("p.json", text))

    def test_unsafe_archive(self):
        path = self.dir / "bad.ipa"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("../outside.txt", "x")
        with self.assertRaises(entitlement_check.Problem):
            entitlement_check.check(path, POLICY)
        self.assertFalse((self.dir.parent / "outside.txt").exists())


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "needs macOS and clang")
class EntitlementSigned(TempCase):
    """Signs a tiny program ad hoc (no certificate, no keychain) and reads it back. It is never run."""

    def app(self, entitlements, sign=True):
        app = self.dir / "Payload" / "Timer.app"
        app.mkdir(parents=True)
        source = self.write("main.c", "int main(void) { return 0; }\n")
        subprocess.run(["clang", str(source), "-o", str(app / "Timer")], check=True, capture_output=True)
        (app / "Info.plist").write_bytes(plistlib.dumps(
            {"CFBundleIdentifier": "com.example.timer", "CFBundleExecutable": "Timer", "CFBundlePackageType": "APPL"}))
        if sign:
            plist = self.dir / "e.plist"
            plist.write_bytes(plistlib.dumps(entitlements))
            subprocess.run(["codesign", "--force", "--sign", "-", "--identifier", "com.example.timer",
                            "--entitlements", str(plist), str(app)], check=True, capture_output=True)
        else:
            subprocess.run(["codesign", "--remove-signature", str(app / "Timer")], check=True, capture_output=True)
        return app

    def result(self, path):
        return call(entitlement_check.main, "--policy", self.write("p.json", json.dumps(POLICY)), path)

    def test_allowed_app_and_ipa(self):
        app = self.app({"com.apple.security.app-sandbox": True, "com.apple.security.network.client": True})
        self.assertEqual(self.result(app)[0], 0)
        ipa = self.dir / "Timer.ipa"
        with zipfile.ZipFile(ipa, "w") as archive:
            for path in app.rglob("*"):
                archive.write(path, path.relative_to(self.dir))
        code, out = self.result(ipa)
        self.assertEqual(code, 0, out)

    def test_extra_entitlement(self):
        code, out = self.result(self.app({"com.apple.security.device.camera": True}))
        self.assertEqual(code, 1)
        self.assertIn("com.apple.security.device.camera is not in the policy", out)

    def test_unsigned(self):
        code, out = self.result(self.app({}, sign=False))
        self.assertEqual(code, 1)
        self.assertIn("no readable signature", out)

    def test_wrong_path(self):
        self.assertEqual(self.result(self.dir / "missing.app")[0], 1)


class KeychainPromptGuard(TempCase):
    CALL = "let status = SecItemAdd(query as CFDictionary, nil)\n"

    def test_source(self):
        risky = keychain_prompt_guard.is_risky
        self.assertTrue(risky(self.CALL))
        self.assertTrue(risky("// TODO: #if DEBUG\n" + self.CALL))
        self.assertFalse(risky("#if DEBUG\nlet store = Memory()\n#else\n" + self.CALL + "#endif\n"))
        self.assertFalse(risky("let q = [kSecUseDataProtectionKeychain: true]\n" + self.CALL))
        self.assertFalse(risky("// SecItemAdd is not used here\nlet x = 1\n"))
        self.assertTrue(risky('let u = "https://example.com"; ' + self.CALL))

    def test_command_line(self):
        self.write("App/Store.swift", self.CALL)
        self.write("AppTests/StoreTests.swift", self.CALL)
        self.write("Pods/Lib.swift", self.CALL)
        code, out = call(keychain_prompt_guard.main, self.dir)
        self.assertEqual(code, 1)
        self.assertIn("1 file(s)", out)
        self.assertEqual(call(keychain_prompt_guard.main, self.dir, "--handled", "SecItemAdd")[0], 0)
        self.assertEqual(call(keychain_prompt_guard.main, self.dir / "none")[0], 2)
        self.assertEqual(call(keychain_prompt_guard.main, self.dir, "--handled", "(")[0], 2)


if __name__ == "__main__":
    unittest.main()
