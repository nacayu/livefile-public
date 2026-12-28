# Changelog

## Public edition (2026-12-28)

- First public release. Account-only access: local registration/login,
  administrator and regular roles; anonymous visitors see nothing.
- Removed from the author's private deployment: the Dream extension, the
  third-party SSO / edge-proxy integration, per-document ACLs and access
  requests, share tokens, trusted-network and public-alias bypasses, and
  the private comment-cron tooling.
- Added `livefile user add|list|remove` for account management and a
  `/register` page for self-service regular accounts.
