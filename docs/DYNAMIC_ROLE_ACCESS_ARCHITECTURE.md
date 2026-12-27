# Dynamic role access architecture

## Identity and active workspace

Each person remains one `users` row with a unique ID. `user_role_grants` stores administrator-approved workspace grants. Every login creates an `auth_sessions` row keyed by the rotating refresh-token family. Access tokens carry that session family as `sid`; request authorization reloads the active role and its grant from PostgreSQL. A role switch changes only that session row and issues a new access token. It does not change the user ID, refresh-token family, or historical actor IDs.

```mermaid
sequenceDiagram
  actor Person
  participant Web as React application
  participant API as FastAPI
  participant DB as PostgreSQL
  Person->>Web: Sign in with unique account
  Web->>API: POST /auth/login
  API->>DB: Verify identity and load grants
  API->>DB: Create AuthSession with least-privilege default
  API-->>Web: Access token + granted role labels
  Person->>Web: Select a displayed workspace
  Web->>API: POST /auth/select-role
  API->>DB: Verify grant for this identity and session
  API->>DB: Save active role and audit the switch
  API-->>Web: New access token + effective permissions
  Web->>API: Protected request with bearer token
  API->>DB: Resolve sid, user, active role, live grant
  API-->>Web: Allow only permissions of active workspace
```

## Session safeguards

- Role grants and active role are database state, not claims trusted from the browser.
- A removed grant clears the session's active role on its next authenticated request. That session then has no effective permissions until it selects another still-granted workspace.
- Password reset, account deactivation, and legacy-role reset revoke refresh families and delete session rows.
- Refresh rotates the single-use refresh token and preserves the active role only if the grant remains valid.
- Separate browser login families keep independent active workspaces. Every request still resolves permissions against the same permanent user identity.
- Approvals compare `Approval.requested_by` with the permanent `User.id`. Role switching, refresh, logout, and later login cannot make the same person a checker for their request.
- Administrator grants remain separate. Only an existing administrator identity retains the `ADMIN` workspace; workspace-grant updates cannot add it to an operational user or grant the actor roles to themselves.

## Database additions

Alembic `0004` is additive. It creates `user_role_grants`, `auth_sessions`, and `workflow_events`. Existing users receive the equivalent legacy workspace grant. Active, unrevoked refresh families receive a session record with the former role mapping. Existing records are retained. The migration was applied to the isolated `phase10_1_dev` database; test runs target `phase10_1_test` only.

## API additions

- `GET /api/v1/auth/roles`: identity's current grants and active workspace.
- `POST /api/v1/auth/select-role`: grant-checked workspace switch.
- `PUT /api/v1/users/{id}/role-grants`: administrator-only grant replacement with no self-grant or `ADMIN` grant.
- `GET /api/v1/dashboard/work-queue`: current workspace counts from stored rows.
- `GET /api/v1/activity`: authenticated historical activity, optionally scoped to a visible case, document, or batch.
- `GET /api/v1/workflow/results/{result_id}/lifecycle`: current stage projection from existing workflow records.

## Team accounts

The existing user-management screen creates unique accounts and now edits explicit workspace grants. The five names supplied in the project brief are not seeded with guessed email addresses or passwords. An administrator can create each account with their real approved address and a temporary password entered in the local UI, then grant one or more operational workspaces. Passwords are never embedded in source or these documents.

## Permission mapping

See [ROLE_PERMISSION_MATRIX.md](ROLE_PERMISSION_MATRIX.md) for full legacy-role mapping, effective permission sets, and operational boundaries.
