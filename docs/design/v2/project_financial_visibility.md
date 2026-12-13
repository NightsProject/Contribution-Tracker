# Project Financial Visibility

## Context

Project pages show a ledger to owners, co-owners, members, and public viewers.
The design requires project-scoped authorization and warns against leaking
private financial data, but the design did not say which rows each role sees.

## Decision

- Owners and co-owners see every contribution and expense in the project.
- Members see every approved contribution, every posted or reversed expense,
  and their own pending, rejected, or reversed contributions.
- Public viewers who are not members see only the project summary: approved
  contribution total, posted expense total, available balance, and approved
  contribution rows without proof links.
- Proof images are visible only to the submitter and to the owner or co-owner.
- Receipt images are visible only to project members.
- Global administrators do not get project visibility from their admin role.

## Consequences

- A member cannot browse another member's pending or rejected payment details;
  they see only approved rows plus their own history.
- A rejected payment's reason is visible to its submitter and to managers, not
  to other members.
- Public viewers can judge whether a project is active without seeing private
  proof or expense receipts.

## Alternatives considered

- Show every row to every member: simpler, but exposes rejection reasons and
  payment references that are not needed for participation.
- Hide the ledger from non-members entirely: rejected because public projects
  are meant to be transparent about approved totals.

## Implementation

- `project_page` in `app/routes/projects.py` builds the row sets per role.
- Proof and receipt routes check project membership and the submitter or
  manager role before reading the private file.
- Template sections for pending review, expenses, and join-link controls are
  rendered only for the roles that may act on them, while the service layer
  repeats the check for every mutation.

## Status

Implemented.
