#!/usr/bin/env python3
# Copyright 2026 Synergistic Solutions Unlimited LLC
# SPDX-License-Identifier: Apache-2.0
"""Check app icon PNG files, .appiconset and .iconset folders before a build. Reads only.

Exit 0: no errors, 1: at least one error, 2: bad arguments.
"""
import argparse
import json
import os
import struct
import sys

SIGNATURE = b"\x89PNG\r\n\x1a\n"


class Report:
    def __init__(self):
        self.rows = []

    def add(self, level, path, message):
        self.rows.append((level, path, message))

    @property
    def errors(self):
        return [r for r in self.rows if r[0] == "error"]


def read_png(path):
    """Facts from the PNG header and the chunks before the image data. Pixels are not decoded."""
    with open(path, "rb") as fh:
        if fh.read(8) != SIGNATURE:
            raise ValueError("not a PNG file")
        info = {"transparency": False, "profile": False}
        while True:
            head = fh.read(8)
            if len(head) < 8:
                raise ValueError("the PNG file ends early")
            size, kind = struct.unpack(">I4s", head)
            if kind == b"IDAT":
                break
            data = fh.read(size)
            fh.read(4)
            if kind == b"IHDR":
                if len(data) != 13:
                    raise ValueError("bad PNG header")
                info["width"], info["height"], _, colour = struct.unpack(">IIBB", data[:10])
                info["alpha"] = colour in (4, 6)
            elif kind == b"tRNS":
                info["transparency"] = True
            elif kind in (b"iCCP", b"sRGB", b"cICP"):
                info["profile"] = True
    if "width" not in info:
        raise ValueError("bad PNG header")
    return info


def check_png(path, report, size=None, opaque=False):
    try:
        info = read_png(path)
    except (OSError, ValueError) as e:
        return report.add("error", path, "cannot read: %s" % e)
    width, height = info["width"], info["height"]
    if size and (width, height) != (size, size):
        report.add("error", path, "is %dx%d, expected %dx%d" % (width, height, size, size))
    elif width != height:
        report.add("error", path, "is not square (%dx%d)" % (width, height))
    if info["alpha"] or info["transparency"]:
        if opaque:
            report.add("error", path, "has an alpha channel; the store icon must not")
        else:
            report.add("note", path, "has an alpha channel")
    if not info["profile"]:
        report.add("warning", path, "has no colour profile; tag it as sRGB or Display P3")


def check_appiconset(folder, report):
    contents = os.path.join(folder, "Contents.json")
    try:
        with open(contents, encoding="utf-8") as fh:
            images = json.load(fh)["images"]
        slots = [(i, round(float(i["size"].split("x")[0]) * int(i.get("scale", "1x").rstrip("x")))) for i in images]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return report.add("error", contents, "cannot read: %s" % e)
    store = False
    listed = set()
    for image, pixels in slots:
        name = image.get("filename")
        if not name:
            report.add("warning", folder, "the %s %s slot has no file" % (image.get("idiom"), image["size"]))
            continue
        listed.add(name)
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            report.add("error", path, "is listed in Contents.json but missing")
            continue
        default = not image.get("appearances")
        is_store = pixels == 1024 and image.get("idiom") in ("ios-marketing", "watch-marketing", "universal") and default
        store = store or is_store
        check_png(path, report, pixels, opaque=is_store)
    if not store and any(i.get("idiom") != "mac" for i, _ in slots):
        report.add("error", folder, "has no 1024x1024 store icon")
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(".png") and name not in listed:
            report.add("warning", os.path.join(folder, name), "is not listed in Contents.json")


def check_iconset(folder, report):
    for points in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            path = os.path.join(folder, "icon_%dx%d%s.png" % (points, points, "@2x" if scale == 2 else ""))
            if os.path.exists(path):
                check_png(path, report, points * scale)
            else:
                report.add("error", path, "is missing")


def check(path, report, store=False):
    path = path.rstrip("/")
    if path.endswith(".appiconset"):
        check_appiconset(path, report)
    elif path.endswith(".iconset"):
        check_iconset(path, report)
    elif path.lower().endswith(".png"):
        check_png(path, report, 1024 if store else None, opaque=store)
    else:
        report.add("error", path, "is not a .png, .appiconset or .iconset")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="icon_check", description=__doc__.split("\n")[0])
    ap.add_argument("paths", nargs="+", metavar="PATH", help=".png file, .appiconset folder or .iconset folder")
    ap.add_argument("--store-icon", action="store_true", help="treat each .png as the 1024x1024 store icon")
    args = ap.parse_args(argv)
    report = Report()
    for path in args.paths:
        check(path, report, args.store_icon)
    for level, path, message in report.rows:
        print("%s %s %s" % (level.upper(), path, message))
    print("%d path(s) checked, %d error(s)" % (len(args.paths), len(report.errors)))
    return int(bool(report.errors))


if __name__ == "__main__":
    sys.exit(main())
