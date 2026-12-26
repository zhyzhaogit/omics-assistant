# Omics Assistant auth route/resource matrix

This matrix defines authorization and owner isolation for Omics Assistant `fusion_api` routes. The baseline column records the original exposure during the v2 rollout.

| Method | Route | Baseline | Access contract | Owner scope | CSRF | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/health` | public | public | not user-owned | not required | Liveness/readiness only. |
| GET | `/api/v1/auth/config` | planned | public | not user-owned | not required | Returns mode, CSRF requirement, OIDC placeholder URL, and registration flag. |
| GET | `/api/v1/auth/session` | planned | public silent session probe | current user when authenticated | not required | Returns `authenticated=false` instead of 401 so login route guards do not emit browser console noise. |
| GET | `/api/v1/auth/me` | planned | authenticated or disabled-mode dummy user | current user | not required | Returns anonymous/401 in local mode without valid session. |
| GET | `/api/v1/auth/csrf` | planned | public before login and authenticated after login | session-scoped token | not required | Issues token for cookie-authenticated mutations. |
| POST | `/api/v1/auth/login` | planned | public credential exchange | session creation | CSRF required | Generic failure body; 429 includes Retry-After. |
| POST | `/api/v1/auth/register` | planned | public when registration is enabled | session creation | CSRF required | Duplicate usernames return 409, including concurrent registration attempts. |
| POST | `/api/v1/auth/logout` | planned | authenticated | current session | CSRF required | Revokes current server-side session and clears cookie. |
| POST | `/api/v1/auth/logout-all` | planned | authenticated | all sessions for current user | CSRF required | Revokes all user sessions; used by account/security UI. |
| GET | `/api/v1/capabilities` | public/global | protected | owner-scoped current-user capability view | not required | Must not leak internal executor URL. |
| GET | `/api/v1/projects` | public/global | protected | owner-scoped project list | not required | User sees only owned projects. |
| POST | `/api/v1/projects` | public/global mutation | protected | owner-scoped project create | CSRF required | New project owner is current user. |
| PATCH | `/api/v1/projects/{project_id}` | public/global mutation | protected | owner-scoped project update | CSRF required | Cross-user project id returns 404. |
| DELETE | `/api/v1/projects/{project_id}` | public/global mutation | protected | owner-scoped project delete | CSRF required | Cross-user project id returns 404. |
| GET | `/api/v1/projects/{project_id}/tasks` | public/global | protected | owner-scoped project task list | not required | Derives ownership from project. |
| GET | `/api/v1/projects/{project_id}/packages` | new | protected | owner-scoped project package environment read | not required | Proxies to executor; cross-user project id returns 404; never leaks internal executor URL. |
| POST | `/api/v1/projects/{project_id}/packages` | new mutation | protected | owner-scoped project package install | CSRF required | Strict package spec validation; cross-user project id returns 404; translates 409/422/507/502/503 without leaking internal executor URL. |
| POST | `/api/v1/projects/{project_id}/packages/stream` | new mutation/SSE | protected | owner-scoped project package streaming install | CSRF required | Streams real-time stdout/stderr install progress and terminal InstallPackagesResponse; cross-user project id returns 404; never leaks internal executor URL. |
| DELETE | `/api/v1/projects/{project_id}/packages` | new mutation | protected | owner-scoped project package overlay reset | CSRF required | Validates `ecosystem` (`all|python|r`); cross-user project id returns 404; never leaks internal executor URL. |
| GET | `/api/v1/templates` | public/global | protected | owner-scoped template list | not required | Includes built-in templates and templates owned by the current user. |
| POST | `/api/v1/templates` | public/global mutation | protected | owner-scoped template create | CSRF required | New template owner is the current user. |
| DELETE | `/api/v1/templates/{template_id}` | public/global mutation | protected | owner-scoped template delete | CSRF required | Cross-user or built-in template ids return 404. |
| GET | `/api/v1/sessions` | public/global | protected | owner-scoped session list | not required | Optional project filter must also be owner-scoped. |
| POST | `/api/v1/sessions` | public/global mutation | protected | owner-scoped session create | CSRF required | Auth modes compute workspace path server-side. |
| GET | `/api/v1/sessions/{session_id}` | public/global | protected | owner-scoped session read | not required | Cross-user session id returns 404. |
| PATCH | `/api/v1/sessions/{session_id}` | public/global mutation | protected | owner-scoped session rename | CSRF required | Cross-user session id returns 404. |
| DELETE | `/api/v1/sessions/{session_id}` | public/global mutation | protected | owner-scoped session delete | CSRF required | Does not delete physical workspace files in this plan. |
| GET | `/api/v1/sessions/{session_id}/projection` | public/global | protected | owner-scoped projection | not required | Hydrates messages, runs, files, artifacts, plan, replays for owner only. |
| GET | `/api/v1/sessions/{session_id}/events` | public/global | protected | owner-scoped event list | not required | `run_id` filter must belong to same session/user. |
| GET | `/api/v1/sessions/{session_id}/traces` | public/global | protected | owner-scoped trace list | not required | Derives ownership from session. |
| POST | `/api/v1/sessions/{session_id}/files` | public/global mutation | protected | owner-scoped file registration | CSRF required | Path metadata must remain within authorized workspace. |
| POST | `/api/v1/sessions/{session_id}/files/upload` | public/global mutation | protected | owner-scoped file upload | CSRF required | Upload target is server-computed owner workspace. |
| GET | `/api/v1/sessions/{session_id}/files` | public/global | protected | owner-scoped file list | not required | Derives ownership from session. |
| GET | `/api/v1/sessions/{session_id}/files/{file_id}/preview` | public/global | protected | owner-scoped uploaded-file preview | not required | Owner check precedes bounded preview generation. |
| GET | `/api/v1/sessions/{session_id}/files/{file_id}/content` | public/global | protected | owner-scoped uploaded-file content | not required | Owner check precedes path resolution and file read. |
| DELETE | `/api/v1/sessions/{session_id}/files/{file_id}` | public/global mutation | protected | owner-scoped uploaded-file delete | CSRF required | Removes uploaded file record and file within authorized workspace. |
| POST | `/api/v1/sessions/{session_id}/load-example` | public/global mutation | protected | owner-scoped example dataset loader | CSRF required | Copies bundled example dataset files into authorized session workspace and registers them idempotently. |
| POST | `/api/v1/sessions/{session_id}/compact` | public/global mutation | protected | owner-scoped session context compaction | CSRF required | Summarizes older conversation turns into a research memo while preserving recent messages, workspace files, runs, and SHA-256 artifacts; rejects active runs with 409. |
| GET | `/api/v1/sessions/{session_id}/artifacts` | public/global | protected | owner-scoped artifact list | not required | Derives from session/files. |
| GET | `/api/v1/sessions/{session_id}/artifacts/tree` | public/global | protected | owner-scoped artifact tree | not required | File-system traversal remains contained. |
| GET | `/api/v1/sessions/{session_id}/artifacts/{artifact_id}/preview` | public/global | protected | owner-scoped artifact preview | not required | Owner check precedes path resolution. |
| GET | `/api/v1/sessions/{session_id}/artifacts/{artifact_id}/content` | public/global | protected | owner-scoped artifact content | not required | Owner check precedes file read. |
| GET | `/api/v1/sessions/{session_id}/plan` | public/global | protected | owner-scoped plan read | not required | Derives from session. |
| GET | `/api/v1/sessions/{session_id}/tasks` | public/global | protected | owner-scoped task read | not required | Derives from session. |
| DELETE | `/api/v1/sessions/{session_id}/tasks/{task_id}` | public/global mutation | protected | owner-scoped task archive | CSRF required | Cross-user task/session returns 404. |
| GET | `/api/v1/sessions/{session_id}/runs` | public/global | protected | owner-scoped run list | not required | Derives from session. |
| POST | `/api/v1/sessions/{session_id}/runs/{run_id}/cancel` | public/global mutation | protected | owner-scoped run cancel | CSRF required | Run must belong to session and user. |
| GET | `/api/v1/sessions/{session_id}/runs/{run_id}` | public/global | protected | owner-scoped run read | not required | Cross-user run returns 404. |
| GET | `/api/v1/sessions/{session_id}/runs/{run_id}/stream` | public/global SSE | protected | owner-scoped resumable run SSE stream | not required | Cross-user run returns 404; replays events with `sequence > cursor` and tails live until run completion. |
| GET | `/api/v1/sessions/{session_id}/plan-approval` | public/global | protected | owner-scoped plan approval read | not required | Derives from session/run. |
| POST | `/api/v1/sessions/{session_id}/runs/{run_id}/plan-approval` | public/global mutation | protected | owner-scoped plan approval write | CSRF required | Run must belong to current user. |
| GET | `/api/v1/sessions/{session_id}/contract` | public/global | protected | owner-scoped contract read | not required | Reads research contract. |
| POST | `/api/v1/sessions/{session_id}/contract` | public/global mutation | protected | owner-scoped contract write | CSRF required | Updates research contract. |
| POST | `/api/v1/sessions/{session_id}/governance/finalize` | public/global mutation | protected | owner-scoped governance finalize | CSRF required | Triggers critic and evidence pipelines. |
| GET | `/api/v1/sessions/{session_id}/bio/validation-primers` | public/global | protected | owner-scoped bio validation primers query | not required | Reads or designs qPCR primers for target genes in workspace. |
| GET | `/api/v1/sessions/{session_id}/scientific-report` | public/global | protected | owner-scoped scientific report read | not required | Synthesizes governance, consensus, and critic findings. |
| GET | `/api/v1/sessions/{session_id}/export-dossier` | public/global | protected | owner-scoped scientific research dossier ZIP export | not required | Bundles offline REPORT.html, data CSVs, and SHA-256 checksums. |
| POST | `/api/v1/sessions/{session_id}/signoff` | public/global mutation | protected | owner-scoped scientist signoff write | CSRF required | One review per completed run with a frozen report. Explicit self-reported name, role and decision. SHA-256 content digest. |
| GET | `/api/v1/sessions/{session_id}/memories` | public/global | protected | owner-scoped session memories read | not required | Recalls memories for session. |
| GET | `/api/v1/projects/{project_id}/memories` | new | protected | owner-scoped project memories read | not required | Lists project memories and optionally global approved memories. |
| POST | `/api/v1/projects/{project_id}/memories` | public/global mutation | protected | owner-scoped project memories write | CSRF required | Creates memory in project. |
| POST | `/api/v1/memories/{memory_id}/approve` | public/global mutation | protected | owner-scoped memory approve | CSRF required | Approves candidate memory. |
| DELETE | `/api/v1/sessions/{session_id}/artifacts/{artifact_id}` | new mutation | protected | owner-scoped artifact delete | CSRF required | Deletes unsigned artifact; returns 409 when protected by ScientistSignoff or active run. |
| GET | `/api/v1/sessions/{session_id}/notes` | new | protected | owner-scoped session note read | not required | Returns persistent session notebook content. |
| PUT | `/api/v1/sessions/{session_id}/notes` | new mutation | protected | owner-scoped session note write | CSRF required | Upserts persistent session notebook content. |
| POST | `/api/v1/sessions/{session_id}/fork` | new mutation | protected | owner-scoped session fork | CSRF required | Forks messages up to `message_index` and uploaded files into a new session without copying signoffs. |
| POST | `/api/v1/sessions/{session_id}/duplicate` | new mutation | protected | owner-scoped session duplicate | CSRF required | Duplicates full session messages, files, unsigned artifacts, and notes into a new session. |
| PUT | `/api/v1/sessions/{session_id}/messages/{message_index}/feedback` | new mutation | protected | owner-scoped message feedback write | CSRF required | Saves thumbs-up/down rating and optional comment on a session message. |
| DELETE | `/api/v1/sessions/{session_id}/messages/{message_index}/feedback` | new mutation | protected | owner-scoped message feedback delete | CSRF required | Clears feedback rating on a session message. |
| GET | `/api/v1/sessions/{session_id}/follow-ups` | new | protected | owner-scoped follow-up suggestions read | not required | Returns deterministic session-grounded follow-up suggestions. |
| GET | `/api/v1/projects/{project_id}/overview` | new | protected | owner-scoped project study hub asset overview | not required | Summarizes shared drive files, locked packages, signed reports, and approved memories for an owned project. |
| POST | `/api/v1/projects/{project_id}/study-preflight` | new mutation | protected | owner-scoped project study design preflight | CSRF required | Runs deterministic sample/confounding/rank pre-flight checks on owned project shared drive files. |
| GET | `/api/v1/projects/{project_id}/files` | new | protected | owner-scoped project shared drive list | not required | Lists project shared drive files filtered optionally by `category=uploads|results`. |
| POST | `/api/v1/projects/{project_id}/files/upload` | new mutation | protected | owner-scoped project shared drive upload | CSRF required | Uploads a file directly into owner-scoped project shared drive. |
| POST | `/api/v1/projects/{project_id}/files/save-from-session` | new mutation | protected | owner-scoped session-to-project file copy | CSRF required | Copies an owned session file or artifact into the project shared drive. |
| POST | `/api/v1/sessions/{session_id}/files/import-from-project` | new mutation | protected | owner-scoped project-to-session file copy | CSRF required | Copies an owned project shared drive file into the session `uploads/` workspace. |
| GET | `/api/v1/projects/{project_id}/files/{file_id}/preview` | new | protected | owner-scoped project shared drive preview | not required | Bounded preview of an owned project shared drive file. |
| GET | `/api/v1/projects/{project_id}/files/{file_id}/content` | new | protected | owner-scoped project shared drive content | not required | Isolated download/inline response for an owned project shared drive file. |
| DELETE | `/api/v1/projects/{project_id}/files/{file_id}` | new mutation | protected | owner-scoped project shared drive delete | CSRF required | Deletes an owned project shared drive record and file. |
| GET | `/api/v1/search` | new | protected | owner-scoped global search | not required | Searches owned projects, tasks (title/id/messages/notes), session files, artifacts, and project drive files. |
| GET | `/api/v1/preferences` | new | protected | owner-scoped user preferences read | not required | Returns persisted user preferences and custom instructions. |
| PUT | `/api/v1/preferences` | new mutation | protected | owner-scoped user preferences write | CSRF required | Persists language, plot format, theme, color scheme, and UI locale preferences. |
| GET | `/api/v1/instructions` | new | protected | owner-scoped custom instructions list | not required | Lists user custom instructions. |
| POST | `/api/v1/instructions` | new mutation | protected | owner-scoped custom instruction create | CSRF required | Creates a user custom instruction. |
| PATCH | `/api/v1/instructions/{instruction_id}` | new mutation | protected | owner-scoped custom instruction update | CSRF required | Updates an owned custom instruction; cross-user returns 404. |
| DELETE | `/api/v1/instructions/{instruction_id}` | new mutation | protected | owner-scoped custom instruction delete | CSRF required | Deletes an owned custom instruction; cross-user returns 404. |
| GET | `/api/v1/skills` | new | protected | owner-scoped skills hub list | not required | Returns built-in skills from the [shared catalog](../../services/skill_catalog.py) (default [`omics_assistant/skills/library/`](../../omics_assistant/skills/library/)), the user's enable overrides and custom `user_skills`. |
| GET | `/api/v1/skills/builtin/{skill_id}` | new | protected | owner-scoped built-in skill read | not required | Returns built-in skill markdown content via safe catalog path validation. |
| PATCH | `/api/v1/skills/builtin/{skill_id}` | new mutation | protected | owner-scoped built-in skill toggle | CSRF required | Persists per-user enable/disable override for a built-in skill. |
| POST | `/api/v1/skills` | new mutation | protected | owner-scoped custom skill create | CSRF required | Creates a custom `SKILL.md` record for the current user. |
| PATCH | `/api/v1/skills/{skill_id}` | new mutation | protected | owner-scoped custom skill update | CSRF required | Updates an owned custom skill; cross-user returns 404. |
| DELETE | `/api/v1/skills/{skill_id}` | new mutation | protected | owner-scoped custom skill delete | CSRF required | Deletes an owned custom skill; cross-user returns 404. |
| GET | `/api/v1/sessions/{session_id}/files/{file_id}/table` | new | protected | owner-scoped paginated tabular file slice | not required | Paginated, sorted, and filtered slice of an owned session CSV/TSV file. |
| GET | `/api/v1/sessions/{session_id}/artifacts/{artifact_id}/table` | new | protected | owner-scoped paginated tabular artifact slice | not required | Paginated, sorted, and filtered slice of an owned session CSV/TSV artifact. |
| GET | `/api/v1/compute/metrics` | new | protected | owner-scoped compute telemetry read | not required | Read-only executor CPU, memory, disk, and active worker lease telemetry without internal URLs. |
| POST | `/api/v1/chem/inspect` | new mutation | protected | owner-scoped RDKit molecule inspection | CSRF required | Validates SMILES, computes Lipinski/QED descriptors, and renders 2D SVG via RDKit. |
| GET | `/api/v1/protocols` | new | protected | owner-scoped executable protocols catalog | not required | Lists parameterized multi-stage reproducible research playbooks. |
| POST | `/api/v1/protocols/{protocol_id}/launch` | new mutation | protected | owner-scoped executable protocol launch | CSRF required | Launches a governed multi-stage protocol run in an owned project workspace. |
| GET | `/api/v1/sessions/{session_id}/replays` | public/global | protected | owner-scoped replay list | not required | Lists active (unrevoked) replay shares for session owner. |
| POST | `/api/v1/sessions/{session_id}/replay` | public/global mutation | protected | owner-scoped private replay creation | CSRF required | Public share output must be sanitized and revocable. |
| DELETE | `/api/v1/replays/{share_id}` | public/global mutation | protected | owner-scoped replay revocation | CSRF required | Marks replay revoked so public reads return 404. |
| POST | `/api/v1/sessions/{session_id}/messages` | public/global mutation/SSE | protected | owner-scoped message send and SSE stream | CSRF required | User cannot stream into another user's session. |
| GET | `/api/v1/replays/{share_id}` | public | public sanitized replay | share-id scoped, not owner-scoped | not required | Only sanitized, revocable public snapshot is visible. |
| GET | `/replay/{share_id}/view` | public | public sanitized replay view | share-id scoped, not owner-scoped | not required | Static HTML wrapper for sanitized snapshot. |
