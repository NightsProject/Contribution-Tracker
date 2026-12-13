# Project Lifecycle

## Context

Version 2 needs to know what fields a project requires, whether an owner can
close it, and what happens to its financial history when the project ends.

## Decision

A project requires a name and a visibility choice (`PUBLIC` or `PRIVATE`);
description and payment instructions are optional. A project can be in one of
two states: `ACTIVE` or `ARCHIVED`.

The owner can archive a project. An archived project keeps its pages, members,
contributions, and expenses, but every write action is refused. The owner can
also unarchive it, which makes it active again. Projects are never deleted, so
financial and audit history stays intact. Deleting a project is not part of
this release.

## Consequences

- Archiving is reversible by the owner through **Unarchive project**.
- Archived projects disappear from the public directory and public profiles
  because discovery queries require `status = ACTIVE`.
- Existing members can still open the project and read its ledger while it is
  archived.
- A new project starts as `ACTIVE` with the creator as its `OWNER` member.

## Alternatives considered

- Hard delete with cascading rows: rejected because it destroys auditable
  financial history and private proof references.
- A multi-step closing workflow with reasons and approvals: too much for the
  first release; archiving covers the need with less surface area.

## Implementation

- `projects.status` stores the enum value. `archive_project` and
  `unarchive_project` in `app/services/project_service.py` check the owner and
  write `project.archived` or `project.unarchived` audit entries.
- `POST /projects/{project_id}/archive` and
  `POST /projects/{project_id}/unarchive` call those services.
- Every page template hides write forms when the project is archived, and every
  service write path also checks the state on the server, including reversals.

## Status

Implemented.
