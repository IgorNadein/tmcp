# Baseline and remaining work

Captured 2026-12-07 from the working local installation.

Verified live MCP negotiation: protocol 2025-06-18, 96 tools.
Active resources:
- Terminal v7: d1464565f7da94fadb4e8ad7d19dc21a4b6f101fc19612fc8608a726c266543c
- Sudo v8: 61bebd5d52aceb50bec1b1582a64114495fcc99a410cccc250e9dccde5e8e06b

Previous release checks: three shared JS unit tests, eight browser
regression tests, thirteen legacy resource compatibility checks,
authorization watchdog state tests. Real Android compact UI and
the forced-TTY incorrect-password recovery remain to be verified.
The unverified TTY transport prototype is not part of this baseline.

## Next work
1. Establish reproducible builds, one test entry point, and release artifacts.
2. Migrate production installation only after building and verifying a candidate.
3. Resolve SSH TTY authorization recovery, client ownership and PTY risk boundaries.
4. Develop file manager and further UI components.
5. Test alternative MCP clients and prepare portable installation.

The working installation and previous recovery snapshots remain untouched.
No remote is configured for this repository.
