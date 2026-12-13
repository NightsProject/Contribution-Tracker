# Phase V2 — Projects, Membership, and Project Ledgers

## Goal

Ship the version 2 project feature described in `docs/design/v2/README.md`
without changing v1 shared-pool behavior.

## Scope

- Add a unique username to accounts and generate one at signup.
- Add projects, memberships, invitations, join links, project contributions,
  and project expenses.
- Add project discovery, public profiles, project detail pages, and
  project-scoped proof and receipt access.
- Keep project balances separate from the shared pool and serialize
  balance-changing operations per project.

## Non-goals

- Project deletion, membership removal, and unarchive.
- Per-project QR uploads, project goals, target dates, recurring project
  expenses, and member notifications.
- Administrator access to private project data.

## Exit criteria

- [x] Additive migration `3c7f9a1d2e40` applies cleanly after the v1 migrations
      and backfills usernames for existing accounts.
- [x] Public projects appear in the directory and on the owner profile; private
      projects return not found to non-members.
- [x] Username invitations grant membership only after acceptance.
- [x] An active private join link grants membership; a deactivated link does
      not.
- [x] A submitter cannot review their own payment; a co-owner can review the
      owner's payment.
- [x] Project expenses cannot exceed the available balance and can be reversed
      with a reason.
- [x] v1 pool totals stay unchanged by project activity.
- [x] The full test suite passes.

## Follow-up increment: membership removal and unarchive

- [x] Owner can remove the co-owner or any member; a co-owner can remove
      members; the owner cannot be removed.
- [x] Members and co-owners can leave; the owner cannot leave.
- [x] A removed member's pending payments stay reviewable by the owner.
- [x] Removing or leaving ends project and private file access.
- [x] Owner can unarchive a project; archived projects refuse reversals too.
- [x] Tests cover removal, leaving, role limits, and unarchive.

## Verification

- `uv run pytest` — 74 tests pass.
- Migration upgrade chain applied to a fresh SQLite database, including a
  username backfill check with two colliding email local parts.
- Migration chain upgraded, downgraded, and re-upgraded on PostgreSQL 16, with
  the same backfill check.

## Notes

Decisions and resolved questions are recorded in `docs/design/v2/`.
