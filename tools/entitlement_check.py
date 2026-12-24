#!/usr/bin/env python3
# Copyright 2026 Synergistic Solutions Unlimited LLC
# SPDX-License-Identifier: Apache-2.0
"""Compare the entitlements in a signed .app, .ipa or .xcarchive with an allowlist you keep. macOS only.

Exit 0: everything is allowed, 1: something is not allowed or could not be read, 2: bad arguments or policy.
"""
import argparse
import json
import os
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

MACHO = {bytes.fromhex(m) for m in ("feedface", "cefaedfe", "feedfacf", "cffaedfe",
                                    "cafebabe", "bebafeca", "cafebabf", "bfbafeca")}


class Problem(Exception):
    pass


def load_policy(path):
    """{"default": [keys], "must_be_false": [keys], "apps": {identifier: [keys]}}"""
    try:
        policy = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Problem("cannot read policy %s: %s" % (path, e))
    if not isinstance(policy, dict) or set(policy) - {"default", "must_be_false", "apps"}:
        raise Problem("policy: expected only default, must_be_false and apps")
    apps = policy.get("apps", {})
    if not isinstance(apps, dict):
        raise Problem("policy: apps must map identifiers to lists")
    for keys in [policy.get("default", []), policy.get("must_be_false", []), *apps.values()]:
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise Problem("policy: every list must hold entitlement names")
    return policy


def violations(entitlements, identifier, policy):
    allowed = set(policy.get("default", [])) | set(policy.get("apps", {}).get(identifier, []))
    for key, value in sorted(entitlements.items()):
        if key in policy.get("must_be_false", []):
            if value is not False:
                yield key, "must be false"
        elif key not in allowed:
            yield key, "is not in the policy"


def run(*args):
    return subprocess.run([str(a) for a in args], capture_output=True, timeout=120)


def unpack(ipa, folder):
    """Extract the .ipa. Refuses entries that would land outside the folder, and skips symbolic links."""
    root = folder.resolve()
    with zipfile.ZipFile(ipa) as archive:
        for entry in archive.infolist():
            if not (root / entry.filename).resolve().is_relative_to(root):
                raise Problem("unsafe path in archive: %s" % entry.filename)
            if not stat.S_ISLNK(entry.external_attr >> 16):
                archive.extract(entry, root)


def binaries(root):
    for folder, _, files in os.walk(root):
        for name in sorted(files):
            path = Path(folder) / name
            if path.is_symlink():
                continue
            with path.open("rb") as fh:
                if fh.read(4) in MACHO:
                    yield path


def signed_entitlements(path):
    """Yield (identifier, architecture, entitlements) for each architecture in one signed binary."""
    archs = run("/usr/bin/lipo", "-archs", path)
    if archs.returncode:
        raise Problem("cannot list architectures")
    for arch in archs.stdout.decode().split():
        result = run("/usr/bin/codesign", "-d", "-vv", "--entitlements", "-", "--xml", "--architecture", arch, path)
        identifier = re.search(r"^Identifier=(.+)$", result.stderr.decode("utf-8", "replace"), re.M)
        if result.returncode or not identifier:
            raise Problem("no readable signature for %s" % arch)
        try:
            entitlements = plistlib.loads(result.stdout) if result.stdout.strip() else {}
        except Exception:
            raise Problem("unreadable entitlements for %s" % arch)
        yield identifier[1].strip(), arch, entitlements


def check_folder(root, policy):
    """(number of signed architectures read, list of problems)"""
    count, problems = 0, []
    for path in binaries(root):
        label = path.relative_to(root)
        try:
            for identifier, arch, entitlements in signed_entitlements(path):
                count += 1
                problems += ["%s [%s, %s] %s %s" % (label, identifier, arch, key, why)
                             for key, why in violations(entitlements, identifier, policy)]
        except Problem as e:
            problems.append("%s: %s" % (label, e))
    if not count and not problems:
        problems.append("no signed binaries found")
    return count, problems


def check(path, policy):
    path = Path(path)
    if path.suffix == ".ipa" and path.is_file():
        with tempfile.TemporaryDirectory() as folder:
            unpack(path, Path(folder))
            return check_folder(Path(folder), policy)
    if path.suffix in (".app", ".xcarchive") and path.is_dir():
        return check_folder(path, policy)
    raise Problem("expected an .app, .ipa or .xcarchive")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="entitlement_check", description=__doc__.split("\n")[0])
    ap.add_argument("--policy", required=True, help="JSON allowlist")
    ap.add_argument("paths", nargs="+", metavar="PATH", help=".app, .ipa or .xcarchive")
    args = ap.parse_args(argv)
    try:
        policy = load_policy(args.policy)
    except Problem as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    failed = False
    for path in args.paths:
        try:
            count, problems = check(path, policy)
        except (Problem, OSError, zipfile.BadZipFile, subprocess.SubprocessError) as e:
            count, problems = 0, [str(e)]
        for problem in problems:
            print("ERROR %s: %s" % (path, problem))
        if not problems:
            print("OK %s: %d signed architecture(s) match the policy" % (path, count))
        failed = failed or bool(problems)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
