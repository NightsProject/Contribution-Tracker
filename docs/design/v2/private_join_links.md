# Private Project Join Links

## Decision

An owner-controlled private-project join link is reusable and has no expiry.
While active, it allows direct joining without an additional owner approval.
The owner can activate or deactivate the link.

## Implementation

- Treat the URL as a bearer credential: use a cryptographically random,
  high-entropy token and store only a verifier/hash in the database.
- Do not log, audit, or display the raw token after link creation. Redact it
  from application and proxy logs where possible.
- Check that the project is private and the link is active on every join
  attempt. A deactivated or invalid link must not disclose project details or
  grant membership.
- Make link activation/deactivation an authenticated, CSRF-protected,
  owner-authorized action and record the actor and timestamp in the audit log.
- A successful join creates a project membership directly. Repeated use by an
  existing member must not create duplicate memberships.
- Since links do not expire, deactivation must take effect immediately.

## Resolved in this release

- A project has one join-link row. Creating a new link rotates the token, makes
  the link active, and immediately invalidates the previous token.
- Only the owner can create, activate, or deactivate the link.
- The raw token is shown once, right after creation. It is not stored and
  cannot be displayed again; the owner can replace the link instead.
- A successful join creates one membership and repeated use is a no-op.
- Deactivation takes effect immediately; an inactive or unknown token returns
  not found.
