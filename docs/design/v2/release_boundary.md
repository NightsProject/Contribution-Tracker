# V2 Release Boundary

## Decision

Keep v1 as the stable release and implement v2 on a separate branch based on
the v1 stable baseline. Do not introduce the v2 project feature into the v1
stable branch.

## Implementation

- Treat v1 behavior, especially the shared-pool ledger, as a compatibility
  boundary.
- Make v2 schema changes additive and prove that existing v1 records and
  accounting queries retain their current meaning.
- Keep v2 documentation and implementation decisions under the v2 design
  area so they do not silently redefine v1 decisions.
- Before release, document the v2 migration, deployment, backup, and rollback
  expectations.

The v2 work shipped on `feature/v2-projects`. Migration `3c7f9a1d2e40` adds the
project tables and the `users.username` column. It creates no new v1 rows and
changes no v1 accounting query. The downgrade drops only v2 tables and the
username column.

## Status

Implemented on `feature/v2-projects`; merged into `main` after review.
