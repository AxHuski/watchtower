# Security policy

## Supported code

Security fixes target the current `main` branch. Early development snapshots and historical
commits are not maintained as separate supported releases.

## Reporting a vulnerability

Please do not publish credentials, private snapshots, host paths, account information, or an
unpatched vulnerability in a public issue. Use GitHub's private vulnerability reporting feature
when it is available for this repository, or contact the maintainer privately through the address
listed on the maintainer's GitHub profile.

Include the affected commit, reproduction steps, impact, and any suggested mitigation. Allow time
for confirmation and a coordinated fix before public disclosure.

## Security boundaries

WATCHTOWER is a monitoring interface. It must not contain exchange credentials, submit orders,
mutate WRAITH, or route LLM output into deterministic trading controls. The optional WRAITH bridge
is a one-way, self-hashed local-file reader. A change that weakens any of these boundaries should
be treated as security-sensitive.
