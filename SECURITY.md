# Security Policy

## Reporting a vulnerability

Do not open a public issue containing exploit details, credentials, session
tokens, account data, or logs. Use GitHub's private vulnerability-reporting
feature for this repository. If private reporting is unavailable, open a
minimal issue asking the maintainer to establish a private channel; omit
technical details.

Include the affected version or commit, prerequisites, impact, a minimal
reproduction, and suggested remediation. Remove tokens, passwords, MFA
secrets, email addresses, account names, and balances.

## Response targets

These are project targets, not an SLA: acknowledge critical and high reports
in three business days, establish severity and containment in seven, and
publish a coordinated fix as soon as it is safely validated. Lower-severity
issues are prioritized by exploitability and impact.

## Supported version

Only the latest published release and the default branch receive security
fixes.

## Security boundaries

This integration talks to Monarch through an unofficial, reverse-engineered
API by way of the `monarchmoneycommunity` library. Monarch offers no scoped
or read-only credential: the session token the integration holds can do
everything the Monarch web application can. Anything that can read the Home
Assistant configuration directory or a backup of it can read what the
integration stores there. Balances and other values the integration exposes
as entity state are written to the Home Assistant recorder database like any
other entity.
