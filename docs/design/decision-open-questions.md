# Decision: Open Questions — Contribution Tracker

## Context
Key integration points or design choices that are not yet decided. These should be resolved before the phase that depends on them.

## Open Questions

None for the v2 project release. All v2 questions were resolved and recorded in
`docs/design/v2/`; see `docs/design/v2/README.md` for the answers and the
matching decision files.

---

## Resolved Questions (moved here when decided)

### V2 Project Lifecycle — Resolved
Projects can be archived by the owner but are never deleted, so financial
history stays. One owner and at most one co-owner. See
`v2/project_lifecycle.md` and `v2/project_membership_and_private_access.md`.

### V2 Co-owner Cardinality — Resolved
One co-owner per project. The owner appoints or removes the co-owner. See
`v2/project_membership_and_private_access.md`.

### V2 Expense Policy — Resolved
The owner and co-owner post expenses without a separate review, and an expense
larger than the available balance is refused. See
`v2/project_expense_ledger.md`.

---

## Convention
- Keep this file updated as questions are resolved
- When resolved, move to "Resolved Questions" section
- Create a new `decision-<topic>.md` for the final decision
- Update `docs/design/README.md` table
- Reference in phase plan where the decision unblocks work
