# Contributing to Omics Assistant

Use the [issue forms](https://github.com/zhyzhaogit/omics-assistant/issues/new/choose) for bugs and feature requests. Include a minimal synthetic example and remove credentials, share links and patient identifiers from logs and screenshots. [Report vulnerabilities privately](SECURITY.md).

Branch from `main` in your fork or the shared repository. [CI](.github/workflows/ci.yml) runs on pull requests to `main` and pushes to `main` and `feat/**`. The [pre-commit hooks](.pre-commit-config.yaml) block direct commits to `main` when installed.

## Where to make changes

- Use [omics_assistant/](omics_assistant/) for shared Python modules and [services/](services/) for the web app, API, agent runtime, and executors. Treat the upstream `biomni/` directory as read-only. For naming, attribution, and distribution boundaries, see [migration notes](DETAILS.md#moving-to-v3), [NOTICE](NOTICE), and [license information](license_info.md).
- For event changes, update the [event contract](docs/architecture/fusion-event-contracts.md) first. For API schema changes, update the [OpenAPI snapshot](tests/fixtures/fusion_openapi_snapshot.json), regenerate [TypeScript types](services/fusion_web/src/api/schema.generated.ts) with the web job's `gen:api` script and include both files. CI checks for drift.
- For a bundled skill, review its [coverage entry](docs/skill-coverage.tsv), version, attribution, license and examples. Rebuild the [catalog](omics_assistant/skills/library/catalog.json) with the [catalog builder](scripts/build_skill_catalog.py) and inspect the diff. Include bilingual queries and independent answer keys. See the [validation report](docs/skill-validation.md).
- For a protocol change, keep the catalog labels, stage scripts, input validation, and [method descriptions](DETAILS.md#protocol-methods) aligned.

## Local checks

From the repository root, follow the dependency steps in [CI](.github/workflows/ci.yml). The Python job uses Python 3.11 and uv with the locked `dev` group. The web job uses Node.js 22 and npm with the [web lockfile](services/fusion_web/package-lock.json). See [AGENTS.md](AGENTS.md) for repository conventions.

Start with these offline checks for event documentation, frontend state and the skill catalog. Set the database path to an empty string for offline tests.

```bash
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q tests/test_fusion_platform_docs.py tests/test_fusion_web_state_contracts.py
BIOMNI_FUSION_DB_PATH='' .venv/bin/python scripts/build_skill_catalog.py --check
```

Add a regression case for changed behavior, including the failure path. Run the relevant CI checks before submitting.

- **Python** runs Ruff, pytest with `not live and not e2e`, the catalog check, domain and skill self-tests, and distribution checks.
- **Web** checks API types, runs type checking and tests, then verifies the build, license notices and bundle size.
- **E2E** runs offline Chromium tests against the built frontend and fails on any skip.
- **Compose** validates the release and development configurations.

## Live evaluation and release evidence

For model, prompt or agent pipeline changes, run the full domain evaluation on a dedicated test deployment with registration enabled and a configured model. Live checks consume model tokens. The [stack smoke test](scripts/smoke_dev_stack.py) creates accounts and sessions. Its `--require-chat` option treats skipped model steps as failures.

The [evaluation wrapper](scripts/eval_history.sh) archives full runs under `.runtime/eval-history/`. It directs filtered retests and explicit attempt-count overrides to `partial/`. Keep scorecards local because they contain model answers and session IDs. Report the commit, model, attempts per task, and pass count for one full run. List targeted retests separately.

For a distribution change, use the [CI distribution check](.github/workflows/ci.yml) with the built web app. The [archive verifier](scripts/verify_distribution.py) checks the wheel and source archive for required files, metadata, and excluded assets, then probes imports with upstream Biomni blocked. Inspect the standalone images separately against the [distribution boundary](license_info.md). Verify a fresh deployment and a representative upload before making release claims.

## Pull requests

Target `main` and use the [pull request template](.github/PULL_REQUEST_TEMPLATE.md) to describe the use case, changes, test results and reasons for skips. Include before-and-after screenshots for UI work. Keep dependency changes and lockfiles together. Review the diff for unrelated changes, generated output and private files.
