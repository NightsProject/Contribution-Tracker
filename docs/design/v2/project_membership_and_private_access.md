# Project Membership and Private Access

## Decision

Projects support an owner, a co-owner role, and members. Public projects are
discoverable and open to direct opt-in by active users. Private projects stay
hidden and are joined through an accepted username invitation or an active
owner-controlled join link.

## Implementation

- The project creator becomes its initial owner.
- Represent project membership and role explicitly, with a uniqueness
  constraint preventing duplicate membership for the same project and user.
- Public project discovery allows active users to opt in and submit payments
  without owner approval. Whether opt-in creates persistent membership or
  only enables payment submission remains open. Payment review is separate
  from joining.
- A private username invitation does not grant access until the recipient
  accepts it.
- Joining through an active private link grants membership directly, without
  a separate owner approval step.
- Enforce membership and role checks in every private project page, financial
  query, state-changing route, and private file response.
- Do not show private projects or their membership in public directory,
  profile, or search results.
- Allow removal and leaving through audited services that delete only the
  membership row; financial rows stay.

## Resolved in this release

- One owner and at most one co-owner per project.
- The owner appoints or removes the co-owner from the member list.
- Invitations expire after 7 days. Only one pending invitation per project and
  invitee is allowed; a declined or expired invitation can be sent again.
- Public opt-in creates a persistent `MEMBER` membership.
- The owner can remove the co-owner or any member. A co-owner can remove
  members. The owner cannot be removed.
- A member or co-owner can leave. The owner cannot leave; archiving is the way
  to stop a project.
- Removing or leaving ends access to the project, its proof images, and its
  receipts.
- A removed member's past payments stay in the ledger. Pending payments stay
  pending and the owner can still approve or reject them. The co-owner review
  rule treats a removed submitter as a member.
- A removed user can join again through a public opt-in or an active join
  link; private projects can invite them again.
