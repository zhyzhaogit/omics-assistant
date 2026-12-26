# Omics Assistant development deployment

The product is named 组学助手 / Omics Assistant. Existing image, service,
configuration and volume names below are operational identities, not branding;
keep them unchanged to preserve existing state. See
[the rebrand boundary](../docs/product-rebrand-2026-10-19.md).

This stack reuses the existing `local/biomni-*` images. It does not build or
copy the 14 GB data lake. Only `omics_assistant/` and `services/` are mounted read-only
under `/opt/biomni-next`; secrets and `.runtime/` are not exposed through the
source mount. Development writes go to the ignored `.runtime/workspace`
directory, and the API database has a separate `.runtime/db` mount.

A root `.env` file is required: `fusion-api` and `biomni-runtime` both read it
via `env_file`, and there is no fallback local password. Copy the template,
then set a strong `BIOMNI_LOCAL_PASSWORD` (never commit this file). Keep model
API keys commented out until the previously exposed credentials have been
rotated on the provider side. Executors never receive `.env` values.

```bash
cd /path/to/omics-assistant  # use your actual checkout directory
mkdir -p .runtime/workspace .runtime/db
cp -n .env.example .env   # first checkout only; preserve existing configuration
docker compose -f deploy/compose.dev.yml up -d
```

The development API binds `0.0.0.0:18002` by default (override with
`BIOMNI_DEV_PORT`). Use `http://<host-LAN-IP>:<port>/app/` from a trusted LAN;
do not expose it to the public Internet. The portable production stack is
separate and must remain untouched. Check the development API with:

```bash
curl http://127.0.0.1:18002/health
docker compose -f deploy/compose.dev.yml ps
```

Stop only this development project with:

```bash
docker compose -f deploy/compose.dev.yml down
```

## Backups

`.runtime/db/fusion-dev.sqlite3` and `.runtime/workspace/` hold all persistent
development state and have no other copy. Back them up before changes that
touch the database schema, authentication, or storage, and run one routine
backup per working day while the stack sees use:

The API requires `BIOMNI_FUSION_DB_PATH` in deployed environments. The
in-memory backend is an explicit test-only opt-in and is not a persistence
fallback.

```bash
python3 scripts/backup_dev.py                 # backup + retention (7 daily, 4 weekly)
python3 scripts/backup_dev.py --dry-run       # show what retention would prune
```

Backups are timestamped directories under the ignored `.runtime/backups/`,
each with the database copied through the SQLite online backup API (safe while
the stack runs), a `workspace.tar.gz` snapshot, and a `MANIFEST.txt` with
sizes and SHA-256 checksums. They never contain `.env` or other credentials.

Verify a backup before trusting it — copy `fusion-dev.sqlite3` out of the
backup directory and check it, then drop the copy:

```bash
python3 - <<'EOF'
import sqlite3
con = sqlite3.connect("path/to/restored/fusion-dev.sqlite3")
assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
print("backup verified")
EOF
```

Restoring over a live stack requires stopping the development stack first
(`docker compose -f deploy/compose.dev.yml down`), replacing
`.runtime/db/fusion-dev.sqlite3` and the workspace contents, then starting
the stack again. Never restore into the portable production stack.

`docker-compose.fusion.yml` is a compatibility-only shadow stack for legacy
automation. Its services are gated behind the `legacy-shadow` profile, use the
ignored `.runtime/legacy-shadow-workspace/` directory, and bind ports 8002,
8010, and 8011; do not run it beside the portable production stack.

## Smoke test

With the stack running, verify the full user flow (register, default project,
session, upload, chat, logout) from the repository root:

```bash
python3 scripts/smoke_dev_stack.py
```

Model-dependent turns report SKIP with the runtime error while `.env` has no
model keys; every other step must PASS. The same flow runs as
`pytest -m live` (default pytest runs exclude it), and `pytest -ra` keeps skip
reasons visible.

## Domain evaluation

The smoke test only proves the plumbing works. `scripts/eval_domain.py`
proves the agent's answers are *correct*: it feeds synthetic datasets whose
ground truth is computed independently and grades the returned artifacts
(planted DE signals, exact statistics, missing-file honesty). Run it after
changing the model, prompts, skills, or agent plumbing:

```bash
python3 scripts/eval_domain.py --selftest   # grade fixtures only, no model
python3 scripts/eval_domain.py              # full live run (minutes per task)
python3 scripts/eval_domain.py --task de_analysis
```

A model that answers without executing code fails loudly here. Scorecards
belong in the handoff record; a passing smoke test with a failing eval is a
model problem, not a pipeline problem.

## Frontend development

For frontend HMR, run Vite on the host and point its proxy at the development
port. A separate `npm ci` uses about 168 MB but avoids writing caches into the
read-only migration baseline:

```bash
npm --prefix services/fusion_web ci
VITE_BIOMNI_API_TARGET=http://127.0.0.1:18002 npm --prefix services/fusion_web run dev
```
