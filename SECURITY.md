# Security policy

This document says which releases receive security fixes, how to report a vulnerability, and what the meter does and
does not protect.

## Supported versions

Only the latest release is supported (the highest `v<N>` on the Releases page). Fixes ship as a new release and are
not backported. The Windows build checks GitHub Releases for the latest release and offers to install it
([updater](docs/internals/updater.md)). On Linux, update your clone.

## Reporting a vulnerability

Report privately through GitHub: open the repository's Security tab and choose "Report a vulnerability"
(https://github.com/Freidertp/mhfu-meter/security/advisories/new). Do not open a public issue or pull request for a
security problem.

Include the release number, the platform, and steps or a proof of concept that reproduce the problem. Expect an
acknowledgement within 14 days, usually much sooner. Reporters are credited in the release notes unless they prefer otherwise.

## Verifying downloads

Each release has three assets: `mhfu-meter-windows.zip`, `mhfu-meter-windows.zip.sha256` (the zip's SHA-256) and
`mhfu-meter-windows.cdx.json` (a list of the Python packages the build was made from, in CycloneDX format).

Check the checksum to detect a damaged download:

    sha256sum -c mhfu-meter-windows.zip.sha256

On Windows, in PowerShell, compare the output with the contents of the `.sha256` file:

    Get-FileHash mhfu-meter-windows.zip -Algorithm SHA256

To check that the zip was built by this repository's release workflow, use the GitHub CLI:

    gh attestation verify mhfu-meter-windows.zip --repo Freidertp/mhfu-meter

The release workflow signs a build provenance attestation and an attestation for the package list with GitHub artifact
attestations (Sigstore). Releases after v20 have them; v20 and earlier have only the checksum. The release notes repeat
these steps.

Builds are not code signed ([policy](docs/code-signing-policy.md)), so Windows SmartScreen may still warn. An
attestation shows where a file came from, which is not the same as a code signing certificate.

Releases are immutable: once published, their assets and tag cannot change. The `main` branch and the `v*` tags are
protected against force pushes and deletion, and the repository uses secret scanning, Dependabot alerts and CodeQL.

## What the meter protects

- **Game and emulator.** The meter reads PPSSPP's memory and never writes to it. The read-only access mechanisms are
  described in [memory-access.md](docs/internals/memory-access.md).
- **Live link authentication.** The link is off by default. A connection starts with a mutual HMAC-SHA256 handshake
  keyed with a key derived from the shared passphrase in `[link] key` by scrypt (N = 2^15, r = 8, p = 1, fixed
  protocol salt). Both sides prove they hold the key with fresh nonces, and a mismatch closes the connection. To link
  with meters up to release 20, a meter falls back to their older key, a plain SHA-256 of the passphrase, only when the
  other meter's hello shows it cannot do better; `[link] allow_legacy` is `false` by default, which refuses such meters; set it to `true` only while a partner cannot update. Only RAM values and quest records cross the link, and the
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
- **Offline guessing of the key.** The handshake is visible on the network, so an observer can try passphrases
  offline. scrypt makes each guess expensive, but the legacy SHA-256 key used with meters up to release 20 does not,
  and while `allow_legacy` is true (it is false by default) anyone who can reach your meter can obtain a handshake made
  with the legacy key. Use a long random key, and leave `allow_legacy` at `false`, setting it to `true` only while a
  partner on release 20 or older cannot update yet.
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
