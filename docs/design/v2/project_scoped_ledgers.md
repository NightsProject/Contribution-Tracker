# Project-Scoped Ledgers

## Decision

Each project has an independent financial ledger containing project
contributions and project expenses. Project transactions never enter the
existing v1 shared pool.

## Implementation

- Model project contributions and project expenses as project-scoped financial
  records with explicit project foreign keys. Prefer separate project record
  types/tables over making shared-pool records ambiguously project-aware.
- Store all amounts as positive integer centavos; represent expense deductions
  in balance calculations rather than storing negative amounts.
- Derive a project's available balance from approved contributions and posted
  expenses. Pending or rejected records do not affect the balance.
- Use a project-scoped serialization mechanism for concurrent approvals and
  expense posting. Do not rely on a read-then-write balance check without a
  lock or equivalent transaction guarantee.
- Keep v1 queries and accounting services restricted to v1 shared-pool
  records. Add regression tests that create project activity and assert v1
  totals remain unchanged.
- Preserve financial history with auditable review, posting, and reversal
  records. Do not silently edit or delete posted transactions.

## Resolved in this release

- Project expenses may not take the balance below zero.
- The owner and co-owner post and reverse expenses.
- Payment instructions are free text on the project; there is no project QR
  upload.
- Recurring project expenses are not part of this release.
- Each project has its own `project_ledger_locks` row. Balance-changing
  operations lock that row before reading the balance and writing the record.
