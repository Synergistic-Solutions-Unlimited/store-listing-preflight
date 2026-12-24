#!/usr/bin/env python3
# Copyright 2026 Synergistic Solutions Unlimited LLC
# SPDX-License-Identifier: Apache-2.0
"""Offline lint for app store listing text. Exit 0: no errors, 1: at least one error, 2: bad input or config."""
import argparse
import json
import re
import sys

LIMITS = {"name": 30, "subtitle": 30, "promotionalText": 170, "description": 4000, "whatsNew": 4000}
KEYWORD_BYTES = 100
TEXT = ("name", "subtitle", "promotionalText", "description", "keywords", "whatsNew")
URLS = ("marketingUrl", "supportUrl")
DEFAULTS = {
    "other_platforms": ["android", "google play", "play store"],
    "blocked_terms": [],
    "blocked_keywords": [],
    "disabled_rules": [],
}


def pattern(terms):
    return re.compile(r"(?<!\w)(?:%s)(?!\w)" % "|".join(re.escape(t) for t in terms), re.I) if terms else None


def rules(config):
    """(rule id, level, fields, compiled pattern, message, App Review Guideline to read)"""
    rows = [
        ("AGE-LABEL", "error", TEXT, re.compile(r"(?<![\w$.#])(?:4|9|12|13|16|17|18|21)\s?\+(?!\w)(?!\s*[a-z])", re.I),
         "age label in the text; the store shows the age rating itself", "2.3.8"),
        ("OTHER-PLATFORM", "error", TEXT, pattern(config["other_platforms"]), "names another platform or store", "2.3.10"),
        ("PLACEHOLDER", "error", TEXT + URLS,
         re.compile(r"(?<!\w)(?:lorem ipsum|placeholder|todo|tbd|coming soon|work in progress)(?!\w)", re.I),
         "placeholder or unfinished wording", "2.1"),
        ("TEMPLATE", "error", TEXT + URLS, re.compile(r"\{\{[^}\n]*\}\}|\[[^\]\n]{1,60}\]|%@|<[a-z][a-z _-]{0,30}>", re.I),
         "text left over from a template", "2.1"),
        ("PRICE", "warning", TEXT, re.compile(r"[$€£]\s?\d|\d+\s*%\s*off(?!\w)|(?<![\w-])free(?!\w)", re.I),
         "price wording; prices differ by country and change over time", "2.3.7"),
        ("SUPERLATIVE", "warning", TEXT, re.compile(r"#\s?1(?!\d)|(?<!\w)(?:best|top[- ]rated|number one)(?!\w)", re.I),
         "a claim that may be hard to back up", "2.3.1"),
        ("BLOCKED-TERM", "error", TEXT, pattern(config["blocked_terms"]), "is on your blocked_terms list", ""),
        ("BLOCKED-KEYWORD", "error", ("keywords",), pattern(config["blocked_keywords"]),
         "is on your blocked_keywords list", "2.3.7"),
    ]
    return [r for r in rows if r[3] and r[0] not in config["disabled_rules"]]


def lint(record, config=None):
    """List of findings for one localization: dicts with level, field, rule, match, message, guideline."""
    config = dict(DEFAULTS, **(config or {}))
    found = []

    def add(level, field, rule, match, message, guideline=""):
        row = dict(level=level, field=field, rule=rule, match=match, message=message, guideline=guideline)
        if rule not in config["disabled_rules"] and row not in found:
            found.append(row)

    for rule, level, fields, regex, message, guideline in rules(config):
        for field in fields:
            for m in regex.finditer(record.get(field) or ""):
                add(level, field, rule, m[0], message, guideline)
    for field, limit in LIMITS.items():
        size = len(record.get(field) or "")
        if size > limit:
            add("error", field, "LENGTH", str(size), "longer than %d characters" % limit)
    keywords = record.get("keywords") or ""
    size = len(keywords.encode("utf-8"))
    if size > KEYWORD_BYTES:
        add("error", "keywords", "LENGTH", str(size), "longer than %d bytes" % KEYWORD_BYTES)
    terms = [k.strip().lower() for k in keywords.split(",") if k.strip()]
    title = set(re.findall(r"\w+", (record.get("name") or "").lower()))
    for term in dict.fromkeys(terms):
        if terms.count(term) > 1:
            add("warning", "keywords", "DUPLICATE-KEYWORD", term, "listed more than once")
        if len(term) > 3 and term in title:
            add("warning", "keywords", "KEYWORD-IN-NAME", term, "already in the app name")
    return found


def load(path, what):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as e:
        raise ValueError("cannot read %s %s: %s" % (what, path, e))


def load_config(path):
    config = load(path, "config") if path else {}
    if not isinstance(config, dict):
        raise ValueError("config must be an object")
    for key, value in config.items():
        if key not in DEFAULTS or not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError("config: %r is not a known setting with a list of strings" % key)
    return config


def load_listing(path):
    """{locale: {field: text}}. Unknown fields are an error, so that a typo is not silently skipped."""
    data = load(path, "listing")
    if not isinstance(data, dict) or not data or not all(isinstance(v, dict) for v in data.values()):
        raise ValueError("the listing must map each locale to its fields")
    for locale, record in data.items():
        for field, value in record.items():
            if field not in TEXT + URLS or not isinstance(value, str):
                raise ValueError("%s: %r is not a known text field" % (locale, field))
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(prog="metadata_lint", description=__doc__)
    ap.add_argument("listing", help="JSON file: {locale: {field: text}}")
    ap.add_argument("--config", help="JSON config file")
    ap.add_argument("--json", action="store_true", help="print findings as JSON")
    args = ap.parse_args(argv)
    try:
        config, listing = load_config(args.config), load_listing(args.listing)
    except ValueError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    rows = [dict(locale=locale, **f) for locale, record in listing.items() for f in lint(record, config)]
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    else:
        for r in rows:
            see = " (see guideline %s)" % r["guideline"] if r["guideline"] else ""
            print("%s %s %s %s: %r %s%s" % (r["level"].upper(), r["locale"], r["field"], r["rule"], r["match"], r["message"], see))
        errors = sum(r["level"] == "error" for r in rows)
        print("%d error(s), %d warning(s)" % (errors, len(rows) - errors))
    return int(any(r["level"] == "error" for r in rows))


if __name__ == "__main__":
    sys.exit(main())
