# Security Policy

## Reporting a vulnerability

Please do not open a public issue for security problems. Report them privately
to the repository's private security advisory channel on the company GitHub with:

- a description of the issue and its impact;
- steps to reproduce (a proof of concept if available);
- affected versions or commit hashes.

You will receive an acknowledgement within a few business days, and we will
coordinate a disclosure timeline with you.

## Scope

This policy covers the code and configuration in this repository. Third-party
dependencies are covered by their own security policies.

## What must never be committed

- API keys, tokens, passwords, cookies, or private keys
- `.env` files or any local credential material
- Databases, dumps, or snapshots containing real data
- Logs and crash dumps that may contain personal or customer data
- Personal data (names, email addresses, addresses, IDs) unless it is
  anonymized sample data intended for tests

If you find any of the above in the repository or its history, report it to
the repository's private security advisory channel on the company GitHub instead of opening a public issue.
