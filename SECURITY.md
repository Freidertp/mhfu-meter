# Security policy

## Supported versions

Only the latest release is supported. The Windows build updates itself from GitHub Releases.

## Reporting a vulnerability

Please report privately through GitHub: open the repository's Security tab and choose "Report a vulnerability"
(https://github.com/Freidertp/mhfu-meter/security/advisories/new). Do not open a public issue for security problems.

You can expect an acknowledgement within a few days and a fix or a decision as soon as practical.

## Scope

- The live link listener (TCP port 47290 by default, only active when the user enables it).
- The Windows updater: release download, checksum verification, swap and rollback.
- Handling of untrusted data from a partner meter or from the user's own files.

Out of scope: the emulator, the game, and anything that needs an already compromised machine.
