# Security Policy

## Security Architecture

`samsung-tizen-local` is designed to avoid leaving unauthenticated Tizen debug bridges open on your network:

- **Dual-Gate Authentication (`:8765`):** Every HTTP request and WebSocket upgrade to the On-TV Agent (`tv-agent`) is checked against:
  1. **Source IP Allowlist (`allowed_ips`):** Any socket whose normalized IPv4 is not explicitly allowlisted (defaulting to `["127.0.0.1"]` plus your Home Assistant IP) is destroyed immediately before HTTP parsing.
  2. **Bearer Token (`Authorization: Bearer <token>`):** 64-hex-character random secret verified with constant-time comparison.
- **Loopback-Only UI Status (`127.0.0.1`):** `/local-status` and diagnostics `:8766` only accept loopback connections from the TV itself and mask the Bearer token (`token_preview`).
- **SDB Relay Hygiene (`:26201`):** Keep **Connect from Apps2Samsung** (`:26201`) **disabled** in Apps2Samsung TV-Store outside of `.wgt` installation/upgrades.
- **Secret Exclusion:** Runtime tokens (`tv-agent/config.local.json`) and `.wgt` archives are excluded via `.gitignore` and must never be committed.

---

## Reporting a Vulnerability

If you discover a security vulnerability (such as an auth bypass on the On-TV Agent, token leakage in Home Assistant diagnostics/logs, or unsafe socket handling):

1. **Do not** open a public GitHub issue with exploit details or working tokens.
2. Please use **GitHub Private Vulnerability Reporting** (under the repository's **Security → Advisories → Report a vulnerability** tab) or contact `@molhamalnasr` privately to coordinate disclosure.
3. Include a clear description, affected version/component (`custom_components/samsung_tizen_local` or `tv-agent`), and minimal reproduction steps.
