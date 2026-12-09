# ADR-0006 - Role-Based UI Controls

## Status

Accepted

## Decision

The panel hides (or disables, with a stated reason) write controls the
current role may not use. The rule lives in one place:

- `frontend/lib/access.ts`: `can(access, level)` with four levels that mirror
  the backend: `write` (all but VIEWER), `manage` (OWNER, ADMIN), `finance`
  (`can_view_finance` from `GET /businesses/{id}/me`), `owner` (OWNER).
- `frontend/lib/use-my-access.ts`: `useCan(level)`.
- `frontend/components/auth/can.tsx`: `<Can level mode="hide|disable">` and
  `<PermissionNote level>` for sections shown read-only.

Pages never compare roles themselves.

## Rules

- This is a convenience only. The backend (`get_business_membership`,
  `require_*`, `permission_matrix.py`) stays the only enforcement; no check is
  ever removed there because the UI hides a control.
- A backend rule change must be mirrored in `lib/access.ts`.
- Hidden controls take no space: wrap the whole action group, not just its
  buttons. Disabled controls use `aria-disabled` (still focusable), block the
  click, and point `aria-describedby` at a screen-reader text with the reason.
- While the role is loading, nothing is allowed (no flash of controls).

## Verification

`frontend/scripts/role-ui-check.mjs` loads Customers, Branches, Loyalty,
Reminder settings, Team and Services as VIEWER, EMPLOYEE, ADMIN and OWNER
against a mocked API (only `next dev` needs to run) and checks which controls
appear. For EMPLOYEE and OWNER it also checks the appointment form: a new
appointment offers only active services, and editing an appointment keeps
its own inactive or deleted service selected.
