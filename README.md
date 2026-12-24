# store-listing-preflight

Four small offline checks to run before you submit an app for Apple's App Store. They catch some common mistakes. They don't predict what App Review will decide.

| Tool | Checks |
|---|---|
| `metadata_lint.py` | listing text: field lengths, placeholder text, age labels, other platforms, price wording, repeated keywords |
| `icon_check.py` | `.png`, `.appiconset` and `.iconset` icons: size, missing files, alpha channel, colour profile |
| `entitlement_check.py` | entitlements in a signed `.app`, `.ipa` or `.xcarchive`, against an allowlist you write (macOS only) |
| `keychain_prompt_guard.py` | Swift files that call the keychain with no sign of a separate Debug path |

## Install

Clone the repository. You need Python 3.9 or later and nothing else. `entitlement_check.py` also uses `codesign` and `lipo`, so it needs a Mac with Apple's command line tools. None of the tools use the network or change your files.

## Use

```
python3 tools/metadata_lint.py examples/listing.json --config examples/metadata-lint.json
python3 tools/icon_check.py App/Assets.xcassets/AppIcon.appiconset
python3 tools/icon_check.py --store-icon icon-1024.png
python3 tools/entitlement_check.py --policy examples/entitlements.json Timer.ipa
python3 tools/keychain_prompt_guard.py Sources
```

Exit codes: `0` nothing to fix, `1` something to fix, `2` bad arguments, input or config.

### Listing text

The input is a JSON file that maps each locale to its fields: `name`, `subtitle`, `promotionalText`, `description`, `keywords`, `whatsNew`, `marketingUrl` and `supportUrl`. See [`examples/listing.json`](examples/listing.json).

The optional config has four lists: `other_platforms`, `blocked_terms`, `blocked_keywords` and `disabled_rules` (rule names as printed, such as `PRICE`). The first list replaces the built-in one. The next two are empty until you fill them, for example with trademarks you must not use as keywords.

The word rules are in English. The guideline numbers in the output show which part of Apple's [App Review Guidelines](https://developer.apple.com/app-store/review/guidelines/) to read. The rules are our own reading, and Apple changes the guidelines and field limits from time to time.

### Entitlements

Write a policy like [`examples/entitlements.json`](examples/entitlements.json):

- `default`: entitlements any signed program may have
- `must_be_false`: entitlements that must be absent or false, such as `get-task-allow`
- `apps`: extra entitlements for one signing identifier. App extensions and helpers have their own identifiers.

Anything else is reported. The tool doesn't check that a signature or provisioning profile is valid.

### Keychain prompts

On macOS, an item in the login keychain remembers which signed app may read it. A Debug build that is signed differently after each rebuild can make macOS ask for the password again. This tool lists files that call `SecItem...` and mention neither `#if DEBUG` nor `kSecUseDataProtectionKeychain`. It is a text search, so read each file it lists. Use `--handled REGEX` to name your own safe pattern, such as an in-memory store.

## Limits

- `icon_check.py` reads PNG headers, not pixels. It doesn't check compiled asset catalogs, `.icns` files, Icon Composer files or layered tvOS icons.
- A clean result means these checks found nothing. It doesn't mean the app will be approved.

## Tests

```
python3 tests/test_tools.py
```

On a Mac, the tests compile and ad hoc sign a tiny program in a temporary folder. They don't run it, and they don't need a certificate.

## Contributing

Pull requests are closed for now. For security problems, see [SECURITY.md](SECURITY.md).

## License

Copyright 2026 Synergistic Solutions Unlimited LLC. Licensed under the [Apache License 2.0](LICENSE).

Unofficial. Not affiliated with or endorsed by Apple. App Store, macOS, Swift and Xcode are trademarks of Apple Inc.
