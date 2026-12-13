# Usernames and Public Project Discovery

## Decision

Add a unique username to support project invitations and profile discovery.
Public projects are discoverable in a project directory and on their creator's
public profile. Private projects never appear in public discovery surfaces.

## Implementation

- Require usernames to be unique under a documented case-normalization rule.
  Enforce uniqueness in the database, not only in form validation.
- Use usernames for user lookup and invitations; do not use or disclose email
  addresses as public identifiers.
- Let a profile show the username, display name, and public projects needed
  for project discovery. Do not expose email, private-project membership,
  invitations, or private financial information.
- Include only public, active projects in the public directory and creator
  profile. Apply project visibility predicates in server-side queries, not
  only in templates.
- Active users can opt in to a public project and submit payments without
  project-owner approval. Whether opt-in creates persistent membership or
  only enables payment submission remains open.
- Only active registered users may use project discovery and contribution
  flows.

## Resolved in this release

- `users.username` is unique and stored lowercase.
- New accounts get a username generated from the email local part, with a
  numeric suffix when the name is taken. Users can change it from **Account
  settings**.
- Usernames are 3 to 30 characters: lowercase letters, numbers, underscores.
  Reserved route words such as `admin`, `projects`, and `login` are refused.
- Display names stay editable. Email addresses are never used as public
  identifiers.
- Public profiles list only public, active projects owned by that account.
- Opting in to a public project creates one `MEMBER` membership row.
