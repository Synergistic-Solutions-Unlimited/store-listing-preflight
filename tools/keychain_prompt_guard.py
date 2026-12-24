#!/usr/bin/env python3
# Copyright 2026 Synergistic Solutions Unlimited LLC
# SPDX-License-Identifier: Apache-2.0
"""List Swift files that use the keychain with no sign of a separate path for Debug builds.

On macOS, a login keychain item remembers which signed app may read it. A Debug build that is signed
differently after each rebuild can make macOS ask for the keychain password again.

Exit 0: nothing found, 1: at least one file listed, 2: bad arguments.
"""
import argparse
import os
import re
import sys

USES_KEYCHAIN = re.compile(r"\bSecItem(?:Add|CopyMatching|Update|Delete)\b")
HANDLED = r"#if\s+!?\s*DEBUG\b|\bkSecUseDataProtectionKeychain\b"
SKIP = {".git", ".build", "build", "DerivedData", "Pods", "Carthage", "node_modules"}


def without_comments(source):
    """Swift source with comments blanked; strings are kept so that // inside a URL is not a comment."""
    token = re.compile(r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/', re.S)
    return token.sub(lambda m: m[0] if m[0].startswith('"') else " ", source)


def is_risky(source, handled=HANDLED):
    code = without_comments(source)
    return bool(USES_KEYCHAIN.search(code)) and not re.search(handled, code)


def swift_files(root):
    if os.path.isfile(root):
        yield root
        return
    for folder, folders, files in os.walk(root):
        folders[:] = sorted(d for d in folders if d not in SKIP and not d.endswith("Tests"))
        for name in sorted(files):
            if name.endswith(".swift") and not name.endswith(("Test.swift", "Tests.swift")):
                yield os.path.join(folder, name)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="keychain_prompt_guard", description=__doc__.split("\n")[0])
    ap.add_argument("paths", nargs="+", metavar="PATH", help="folder or Swift file")
    ap.add_argument("--handled", action="append", default=[], metavar="REGEX",
                    help="extra pattern that marks a file as handled, such as the name of your in-memory store")
    args = ap.parse_args(argv)
    for path in args.paths:
        if not os.path.exists(path):
            ap.error("not found: %s" % path)
    try:
        handled = "|".join([HANDLED] + ["(?:%s)" % re.compile(p).pattern for p in args.handled])
    except re.error as e:
        ap.error("bad --handled pattern: %s" % e)
    risky = []
    for root in args.paths:
        for path in swift_files(root):
            with open(path, encoding="utf-8", errors="replace") as fh:
                if is_risky(fh.read(), handled):
                    risky.append(path)
    for path in risky:
        print("%s uses the keychain with no Debug path" % path)
    print("%d file(s) to review" % len(risky))
    return int(bool(risky))


if __name__ == "__main__":
    sys.exit(main())
