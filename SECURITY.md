# Security policy

This document says which releases receive security fixes, how to report a vulnerability, and what the meter does and
does not protect.

## Supported versions

Only the latest release is supported. Fixes ship as a new release and are not backported. The Windows build checks
GitHub Releases for the latest release and offers to install it ([updater](docs/internals/updater.md)). On Linux, update
your clone.

## Reporting a vulnerability

Report privately through GitHub: open the repository's Security tab and choose "Report a vulnerability"
(https://github.com/Freidertp/mhfu-meter/security/advisories/new). Do not open a public issue or pull request for a
security problem.

Include the release number, the platform, and steps or a proof of concept that reproduce the problem. Expect an
acknowledgement within a few days. Reporters are credited in the release notes unless they prefer otherwise.

## What the meter protects

- **Game and emulator.** The meter reads PPSSPP's memory and never writes to it. The read-only access mechanisms are
  described in [memory-access.md](docs/internals/memory-access.md).
- **Live link authentication.** The link is off by default. A connection starts with a mutual HMAC-SHA256 handshake
  keyed with `sha256(key)`, where `key` is the shared passphrase in `[link]`. Both sides prove they hold the key with
  fresh nonces, and a mismatch closes the connection. Only RAM values and quest records cross the link, and the
  receiver validates them. A meter never executes data from the network.
- **Updater.** The Windows updater queries the GitHub Releases API over HTTPS and follows redirects only to other
  HTTPS URLs (the authorization header is dropped off `api.github.com`). It accepts a build only if the zip has the
  announced size and its SHA-256 matches the `.sha256` release asset (and GitHub's own digest when present). Extraction
  rejects unsafe paths, and the updater keeps a backup and rolls back after crashed starts.

## What the meter does not protect

- **The link is not encrypted.** After the handshake, traffic is plain TCP without TLS and without a per-message MAC. A
  party on the network path can read it, and can hijack or alter an established connection. The data is game memory
  values and quest records, so the exposure is low, but do not reuse the link key elsewhere. The key is stored in
  plain text in `config.toml`.
- **Key holders are trusted.** Anyone with the key can feed RAM values into your merged result and send complete quest
  records that your meter saves to its history. Records are checked for structure, not for truth. Share the key only
  with your party.
- **The hub accepts connections on all interfaces** unless `bind` is set, and the port must be reachable by
  your partners. The key is the only access control. Use a long random key.
- **The update checksum does not defend against a compromised release.** The zip and its `.sha256` come from the same
  GitHub release, so the check detects corruption and truncation, and a mismatch between the two assets, not a
  maliciously published release. Windows builds are not code signed ([policy](docs/code-signing-policy.md)).

## Scope

In scope:

- The updater: download, SHA-256 verification, extraction, the swap helper and rollback. A way to install a build that
  does not come from this repository's releases is a vulnerability.
- The live link: the TCP listener and the handling of data from a partner meter. Crashes, resource exhaustion or code
  execution caused by malformed partner data are vulnerabilities. A reported weakness that follows from the design
  stated above (no TLS) is treated as a hardening request. Defeating the handshake is a vulnerability.
- Parsing of the user's own files: quest records, recordings, configuration and the game ISO used for icon
  extraction.

Out of scope: the emulator, the game, and anything that requires an already compromised machine.
