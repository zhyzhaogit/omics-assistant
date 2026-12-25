# Contributing to Omics Assistant

Start with a branch from `main`. For a bug report, include the commit, a minimal synthetic input, the command or UI steps, and the expected and observed behavior. Remove credentials, patient identifiers, and private data from logs and screenshots.

The workbench lives in `services/`. See [AGENTS.md](AGENTS.md) for repository conventions and [the event contract](docs/architecture/fusion-event-contracts.md) for changes to the API and UI event stream. [CONTRIBUTION.md](CONTRIBUTION.md) describes the upstream Biomni project.

## Reproduce CI locally

Run these commands from the repository root with Python 3.11, uv, Node.js 22 and npm. The offline tests use synthetic inputs and an isolated database. Dependency installation and browser downloads need network access.

```bash
uv lock --check
uv sync --frozen --no-install-project --only-group dev
npm --prefix services/fusion_web ci

uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
BIOMNI_FUSION_DB_PATH='' uv run --no-sync python -m pytest -q -m "not live and not e2e"
uv run --no-sync python scripts/eval_domain.py --selftest
```

The Python contract test compares the running API schema with `tests/fixtures/fusion_openapi_snapshot.json`. Generate the frontend types from that snapshot and check the diff before submitting an API change.

```bash
npm --prefix services/fusion_web run gen:api
git diff --exit-code -- services/fusion_web/src/api/schema.generated.ts
npm --prefix services/fusion_web run typecheck
npm --prefix services/fusion_web test
npm --prefix services/fusion_web run build
uv run --no-sync python -m playwright install chromium
BIOMNI_FUSION_DB_PATH='' uv run --no-sync python -m pytest tests -m "e2e and not live" -q
```

The E2E job requires a built frontend and zero skipped browser tests. To check Compose configuration without starting containers, run `cp -n .env.example .env` in a fresh checkout, then run both commands.

```bash
docker compose -f docker-compose.yml config --quiet
docker compose -f deploy/compose.dev.yml config --quiet
```

## Verify a live model

Use a [local test stack](README.en.md) with registration enabled and a configured model. These commands create test accounts and sessions and consume model tokens.

```bash
python3 scripts/smoke_dev_stack.py --require-chat
bash scripts/eval_history.sh
```

The first command fails on skipped model steps. The second archives one attempt per task under `.runtime/eval-history/`. It selects the latest passing, regression-free scorecard with the same task set and one attempt per task. An empty history starts a fresh run. If history contains only ineligible records, specify a verified scorecard with `--baseline PATH`. A failed task or regression returns exit code 1.

For targeted retests, use `bash scripts/eval_history.sh --task missing_group_column_honesty`. Filtered runs and explicit `--runs` overrides go to `partial/` and stay out of automatic baseline selection.

For a release, report the commit, model, number of attempts per task, and pass count from one full run. List targeted retests separately. A multi-attempt score uses the best attempt per task. Keep raw scorecards local because they include model answers and session identifiers.

## Submit a pull request

Describe the failure or use case, include a regression test for changed behavior, and list the checks you ran and any skips. Include before-and-after screenshots for UI changes. Commit lockfiles alongside dependency changes. Check the staged diff with `git diff --cached --check`.
