# Shared UI Styling

## Decision

Use a cohesive, responsive visual system across all pages. Shared design tokens,
base components, and application layout live in modular stylesheets loaded by the
Jinja base template; each page template loads its own dedicated stylesheet for
page-specific layout and components. Keep templates semantic and avoid inline
styles for reusable presentation.

## Implementation

- `main.css` imports design tokens, the global base layer, and application
  layout. Authenticated page templates load their own stylesheet through the
  `extra_css` block; dashboard, contributions, expenses, account, admin, and
  projects styles are separated accordingly. Login and signup share the auth
  stylesheet. The project directory, detail, invitation, and public profile
  pages share `projects.css`, which builds on the dashboard summary cards and
  table styles.
  The anonymous landing page loads `public.css` for its hero, summary cards,
  contribution/payment panels, responsive forms, and transaction history table.
- The shared layers define colors, typography, card surfaces, form controls,
  buttons, tables, navigation, focus states, and status messages.
- Authentication pages use a narrow centered card. Dashboard transaction
  filters use a responsive grid that collapses to one column on small screens.
- Summary cards and forms adapt to mobile widths, with full-width action
  buttons on small screens.
- Signed-in pages place role-appropriate primary navigation in a collapsible
  sidebar, without a duplicate brand mark because the app name is already in the
  top bar. At narrow widths the sidebar is a hidden fixed drawer until the
  hamburger opens it; its overlay, Escape key, link selection, and viewport
  resize all close the drawer and restore scrolling.
- Tables use labeled, keyboard-focusable horizontal scroll regions on narrow
  viewports rather than compressing columns into unreadable widths.
- Focus-visible styling, reduced-motion support, and distinct success/error
  message colors improve accessibility.
