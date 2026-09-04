# Biomni Next initial refactor plan

## Goal

Make first login usable without manual project creation, repair authentication
storage wiring, and introduce a source-mounted development stack without
changing the current `biomni-portable-*` deployment.

## Constraints

- Keep Python, FastAPI, React/Vite, Biomni A1, and Docker Compose.
- Reuse existing local base images and mount the existing data lake read-only.
- Keep development state in this repository; never mount the production
  workspace read-write.
- Do not copy secrets, dependency directories, image archives, or data assets.

## Behavior lock

Before production code changes, add regression tests proving:

1. A successful login returns or creates one usable default project.
2. Registration uses the same configured storage instance as the API.
3. Concurrent default-project provisioning is idempotent.
4. A user cannot see or mutate another user's project.

## Implementation sequence

1. Centralize storage retrieval through the FastAPI application state.
2. Add an idempotent `ensure_default_project` storage operation.
3. Call provisioning at the authentication boundary and return its project ID.
4. Add a development Compose overlay with source mounts and reload commands.
5. Run targeted backend tests, frontend test/type checks, Compose validation,
   and storage-usage checks.

## Stop condition

The new repository remains small, the regression suite passes, the development
Compose configuration resolves without touching production, and existing
production containers remain healthy.
