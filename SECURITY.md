# Security policy

## Supported versions

Only the latest release is supported. Fixes are published as a new release and are never backported. The Windows build
checks GitHub Releases for the latest version and offers to install it.

## Reporting a vulnerability

Report privately through GitHub security advisories: open the repository's Security tab and choose "Report a
vulnerability" (https://github.com/Freidertp/mhfu-meter/security/advisories/new). Do not open a public issue or pull
request for security problems.

Include the release number, the platform, and steps or a proof of concept that reproduce the problem. You can expect an
acknowledgement within a few days, and a fix or a decision as soon as practical. Reporters are credited in the release
notes unless they prefer otherwise.

## Scope

In scope:

- The updater: release download, SHA-256 verification, the swap helper and rollback. A way to install a build that does
  not come from this repository's releases counts as a vulnerability.
- The live link: the TCP listener (port 47290 by default, only active when the user enables it) and the handling of
  data from a partner meter. The link is meant for a trusted local network and is not authenticated or encrypted, so
  reports about that design alone are treated as hardening requests. Crashes, resource exhaustion or code execution
  caused by malformed peer data are vulnerabilities.
- Parsing of the user's own files: quest records, recordings, configuration and the game ISO used for icon extraction.

Out of scope: the emulator, the game, and anything that requires an already compromised machine. The meter only reads
emulator memory and never writes to it.
