# Contributing to Omics Assistant

Start with a feature branch from `main`. For a bug report, include the commit, a minimal synthetic input, the command or UI steps, and the expected and observed behavior. Remove credentials, patient identifiers, and private data from logs and screenshots.

## Where to make changes

- Use [omics_assistant/](omics_assistant/) for shared Python modules and [services/](services/) for the web app, API, agent runtime, and executors. Treat the upstream `biomni/` directory as read-only. For naming, attribution, and distribution boundaries, see [migration notes](DETAILS.md#moving-to-v3), [NOTICE](NOTICE), and [license information](license_info.md).
- For an event change, update the [event contract](docs/architecture/fusion-event-contracts.md) first. Check the API against the [OpenAPI snapshot](tests/fixtures/fusion_openapi_snapshot.json) and regenerate the frontend types using the Web job in CI.
- For a bundled skill, review its entry in the [coverage table](docs/skill-coverage.tsv) and update the guide's version, attribution, license and examples. Run `.venv/bin/python scripts/build_skill_catalog.py`, inspect the [catalog diff](omics_assistant/skills/library/catalog.json), then run the same command with `--check`. Include bilingual queries and independent answer keys for the tested scope. See the [validation report](docs/skill-validation.md).
- For a protocol change, keep the catalog labels, stage scripts, input validation, and [method descriptions](DETAILS.md#protocol-methods) aligned.

## Local checks

Use Python 3.11 with uv and Node.js 22 with npm. Follow the dependency setup in [CI](.github/workflows/ci.yml) from the repository root. The Python job installs the locked `dev` group. The Web job uses the lockfile in `services/fusion_web/`. See [AGENTS.md](AGENTS.md) for repository conventions.

With the development environment ready, run these focused offline checks for product identity, skill provenance, and UI contracts. The empty database path keeps tests away from a configured development database.

```bash
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q tests/test_product_branding.py tests/test_skill_catalog.py tests/test_fusion_api_ui.py
```

Add a regression case for changed behavior, including the failure path. Before submitting, run the applicable [CI jobs](.github/workflows/ci.yml) for linting, formatting, offline Python tests, domain fixtures, web type checks, tests, build, Chromium E2E, and Compose validation. The browser job requires a built frontend and zero skipped browser tests.

## Live evaluation and release evidence

Use a dedicated test deployment with registration enabled and a configured model. The [stack smoke test](scripts/smoke_dev_stack.py) creates accounts and sessions. Its `--require-chat` option treats skipped model steps as failures. Live checks consume model tokens.

The [evaluation wrapper](scripts/eval_history.sh) archives full runs under `.runtime/eval-history/`. It directs filtered retests and explicit attempt-count overrides to `partial/`. Keep scorecards local because they contain model answers and session IDs. Report the commit, model, attempts per task, and pass count for one full run. List targeted retests separately.

For a distribution change, use the [CI distribution check](.github/workflows/ci.yml) with the built web app. The [archive verifier](scripts/verify_distribution.py) checks the wheel and source archive for required files, metadata, and excluded assets, then probes imports with upstream Biomni blocked. Inspect the standalone images separately against the [distribution boundary](license_info.md). Verify a fresh deployment and a representative upload before making release claims.

## Pull requests

Describe the use case, changes, checks run, and skips. Include before-and-after screenshots for UI work. Keep dependency changes and lockfiles together. Review the staged diff for unrelated changes, generated output, and private files.
