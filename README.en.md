<div align="center">

# Omics Assistant · 组学助手

**English** | [中文](README.md)

[![CI](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml)
[![Release](https://img.shields.io/badge/Release-v2.1.1-0E5A4D.svg)](https://github.com/zhyzhaogit/omics-assistant/releases/tag/v2.1.1)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB)](pyproject.toml)
[![React 19](https://img.shields.io/badge/Web-React%2019%20%2B%20Vite-61DAFB)](services/fusion_web/package.json)

Self-hosted, reproducible scientific computing workbench for bioinformatics and tabular data analysis.
Upload raw datasets, run Python / Bash / R code inside isolated containers, and export runnable scripts, figures, deterministic QC reports, and SHA-256 verified dossiers.

</div>

<p align="center">
  <img src="docs/assets/workbench-preview.png" alt="Omics Assistant v2.1.1 workbench" width="960" />
</p>

---

## Key Capabilities

- **Data-first execution & multi-omics QC gates**: inspects uploaded files before proposing plans; runs deterministic validation gates across Bulk RNA-seq, scRNA-seq, clinical survival (Cox / KM), and proteomics/metabolomics, degrading honestly on confounded designs instead of fabricating statistics.
- **Isolated Python / R execution with mutable project environments**: Python/Bash and R/Bioconductor run in quota-capped containers (`2 CPU / 3 GiB / 128 PID`); each project gets persistent `uv` (Python) and Posit P3M / Bioconductor (R) package overlays with streaming install logs and HITL package-install approvals.
- **Multi-tab workbench & domain viewers**: view threads, execution traces, artifacts, and scientific reports side by side; includes a 20,000+ row paginated virtual table explorer, RDKit 2D molecule & druglikeness inspector, qPCR validation primers, live executor CPU/RAM telemetry, and 4 color-neutral themes (`Paper` / `Clinical Slate` × `Light` / `Dark`).
- **92 bundled bioinformatics skills & native structured tool-calling**: powered by an XML-free LangGraph tool-calling engine (`native_agent/`) with L1/L2/L3 progressive skill loading, direct MCP tool binding, and SQLite approval recovery in the Fusion API. Includes 92 domain skill guides in [`biomni/know_how/`](biomni/know_how/), guided study pre-flight contracts, and multi-stage executable protocols (`/app/protocols`).
- **Auditable provenance & PI sign-off**: records final scripts, traces, and artifact SHA-256 checksums; supports cryptographic PI sign-off (blocking deletion of signed artifacts), offline Dossier ZIP exports (`REPORT.html` + `environment_lock.json` + `CHECKSUMS.sha256`), and revocable read-only replay links.

---

## One-Click Deployment via an AI Coding Agent

Using **Claude Code, Codex, Cursor, OpenCode, or Antigravity**? Paste the prompt below and let your agent check prerequisites, generate `.env`, build the stack, and verify health automatically:

```text
Deploy Omics Assistant (https://github.com/zhyzhaogit/omics-assistant.git) on this machine by following these steps:

1. Preflight checks:
   - Verify git, docker, and docker compose v2 are installed and the Docker daemon is running.
   - Check that port 18002 is free and at least 10 GB of disk space is available.
   - Clone the repository if not already present and check out tag v2.1.1 (or latest main).

2. Collect required configuration interactively (do not guess, never print secrets to logs, and never commit .env):
   Confirm these 4 settings. Copy .env.example only if .env is absent. Let me enter secrets locally.
   - Local admin username and password (BIOMNI_LOCAL_USERNAME / BIOMNI_LOCAL_PASSWORD; no default fallback).
   - LLM provider credentials (OpenAI, Anthropic, AWS Bedrock, or an OpenAI-compatible custom endpoint with Base URL, API key, and model name).
   - LAN access: localhost only (BIOMNI_BIND_HOST=127.0.0.1) or trusted LAN access (BIOMNI_BIND_HOST=0.0.0.0, and report the host's LAN IP).
   - Optional Bioconductor R image (DESeq2/edgeR/limma, ~10-20 min first build): if yes, set BIOMNI_EXECUTOR_R_DOCKERFILE=docker/standalone/Dockerfile.executor-r-omics.
   Keep BIOMNI_LOAD_DATALAKE=false for fast cold startup.

3. Build and start:
   - Run `docker compose up --build -d` (never run `docker compose down -v`).
   - Wait until all 5 services (egress-proxy, executor-r-base, executor, biomni-runtime, fusion-api) report `healthy`.
   - If any container fails, inspect `docker compose logs` and help resolve the error.

4. Verify and report:
   - Confirm `curl --fail http://127.0.0.1:<port>/health` returns `{"status":"ok","service":"omics-assistant-api"}`.
   - Confirm `/api/v1/auth/config` returns HTTP 200 and unauthenticated `/api/v1/capabilities` returns HTTP 401.
   - Print the local URL, LAN URL (if enabled), login username, and stop/restart commands.
```

---

## Manual Quick Start

Requirements: **Docker 24+** (Compose v2), **≥ 8 GB RAM**, **≥ 10 GB free disk**. The root [`docker-compose.yml`](docker-compose.yml) builds from scratch without downloading the ~14 GB upstream data lake.

### 1. Configure `.env`

```bash
git clone https://github.com/zhyzhaogit/omics-assistant.git
cd omics-assistant
cp -n .env.example .env
```

Edit `.env` and set:
- **Local login password**: replace `BIOMNI_LOCAL_PASSWORD` (no default fallback).
- **LLM provider**: select a provider in [`.env.example`](.env.example) and set `BIOMNI_SOURCE`, `BIOMNI_LLM_MODEL`, and its credentials. For a compatible endpoint, use `BIOMNI_SOURCE=Custom` with `BIOMNI_CUSTOM_BASE_URL` and `BIOMNI_CUSTOM_API_KEY`.

<details>
<summary>Common environment variables</summary>

| Variable | Default | Purpose |
| --- | --- | --- |
| `BIOMNI_BIND_HOST` | `127.0.0.1` | Host bind address; set `0.0.0.0` for trusted LAN access (`http://<LAN-IP>:18002`) |
| `BIOMNI_DEV_PORT` | `18002` | Host HTTP port |
| `BIOMNI_ALLOW_REGISTER` | `true` | Allow self-registration on `/login`; set `false` for single-user setups |
| `BIOMNI_LOAD_DATALAKE` | `false` | The default stack uses uploaded files and mounts the data volume read-only |
| `BIOMNI_MAX_GENERATE_CALLS` | `50` | Maximum LLM turns per user message |
| `BIOMNI_LLM_TIMEOUT_SECONDS` | `180` | Per-request LLM HTTP timeout |
| `BIOMNI_EXECUTOR_R_DOCKERFILE` | `docker/standalone/Dockerfile.executor-r-base` | Set `docker/standalone/Dockerfile.executor-r-omics` to enable `DESeq2` / `edgeR` / `limma` / `ggplot2` |
| `BIOMNI_MODEL_PROFILES_JSON` | empty | Server-allowlisted multi-model profile JSON (`api_key_env` / `base_url_env` supported) for per-run model switching |
| `BIOMNI_MCP_SERVERS` | empty | Whitelisted stdio MCP servers (e.g. [`services/chem_mcp.py`](services/chem_mcp.py) for ChEMBL/PubChem + RDKit) |

</details>

### 2. Build and Start

```bash
docker compose up --build -d
docker compose ps
curl --fail http://127.0.0.1:18002/health
```

### 3. Open and Try the Sample Dataset

- Open `http://127.0.0.1:18002` (or `http://<LAN-IP>:18002` when `BIOMNI_BIND_HOST=0.0.0.0`).
- Click the **`rna_seq_mini`** starter card on the home page ([`examples/rna_seq_mini/`](examples/rna_seq_mini/), 20 genes × 6 samples) to verify data inspection, differential expression, plotting, and governance reports end-to-end.
- Stop stack: `docker compose down` (**do not pass `-v`** unless you intend to wipe persistent volumes).

---

## Architecture

The default deployment uses five services and three networks (`app-net`, `executor-net`, and `egress-net`). Executors use `egress-proxy` for allowlisted outbound access. `fusion-api` and `biomni-runtime` run as non-root (`1000:1000`); executors sit exclusively on `executor-net` with no lateral path to the control plane or SQLite database, and mount `/app/data` read-only.

```mermaid
flowchart TB
    Web["fusion_web<br/>React 19 / Vite SPA"]
    Api["fusion-api (:8002 -> 18002)<br/>app-net · non-root<br/>Auth / SQLite v6 + FTS5 / SSE / Governance & Dossiers"]
    Runtime["biomni-runtime (:8001)<br/>app-net + executor-net · non-root<br/>Native Tool-Calling / L1-L3 Skills / executor-proxy"]
    PyExec["executor (:8010)<br/>executor-net only<br/>Python / Bash · 2C 3G · uv overlay · Stop Proof"]
    RExec["executor-r-base (:8011)<br/>executor-net only<br/>R / Bioconductor · P3M overlay"]

    Proxy["egress-proxy (:3128)<br/>executor-net + egress-net"]

    Web -- "REST + SSE" --> Api
    Api -- "HTTP Stream / Proxy" --> Runtime
    Runtime -- "Isolated Exec" --> PyExec
    PyExec -- "Profile Route" --> RExec
    PyExec --> Proxy
    RExec --> Proxy
```

### Repository Layout & Attribution Boundary

| Path | Ownership & Responsibility |
| --- | --- |
| [`services/fusion_web/`](services/fusion_web/) | Custom React 19 / TypeScript / OpenAPI-typed / route-lazy-loaded workbench & Vitest suite |
| [`services/fusion_api/`](services/fusion_api/) | Custom FastAPI control plane (auth, SQLite `v6` + FTS5 search, SSE, artifact hashing, multi-omics governance, protocols, dossier ZIP) |
| [`services/biomni_runtime/`](services/biomni_runtime/) | Custom runtime service (`native_agent/` structured tool-calling, L1/L2/L3 progressive skills, in-memory graph checkpoints by default, `executor-proxy`) |
| [`services/executor/`](services/executor/) | Custom isolated sandbox (process-group kill, durable stop proofs, per-project Python/R overlays, `/metrics` telemetry) |
| [`services/mcp_registry.py`](services/mcp_registry.py) / [`services/chem_mcp.py`](services/chem_mcp.py) | Custom stdio MCP registry and RDKit / ChEMBL / PubChem cheminformatics service |
| [`biomni/`](biomni/) | Incorporates Stanford [Biomni](https://github.com/snap-stanford/Biomni) (Apache-2.0, see [`NOTICE`](NOTICE)), extended with governance contracts, deterministic gates, memory critic, model profiles, and 92 bundled skill guides |
| [`docker/standalone/`](docker/standalone/) & [`deploy/`](deploy/) | From-scratch Dockerfiles, local dev compose ([`deploy/compose.dev.yml`](deploy/compose.dev.yml)), and TLS reverse-proxy setup ([`deploy/compose.prod-tls.yml`](deploy/compose.prod-tls.yml)) |

---

## v2.1.1 release verification

Candidate `a908fad` passed **25/25 live tasks and 77/77 checks** in one run with `gpt-6.2-sol`, one attempt per task. The synthetic differential expression prompt now specifies independent, unpaired replicates. Regrading the same responses and 45 archived artifacts with stricter checks passed 79/79 checks. Each artifact was verified against its recorded SHA-256 digest. See the [contributing guide](CONTRIBUTING.md) for reproduction steps.

### v2.1.0 historical baseline

The [v2.1.0 release checks](https://github.com/zhyzhaogit/omics-assistant/actions/runs/51542348011) ran on commit `3b95aea`.

| Release check | Result |
| --- | --- |
| Python job | 1,357 passed. The 11 skips covered 10 browser tests and one frontend typecheck/build test, run by the E2E and Web jobs |
| Web job | API types, typecheck, build and 307 tests passed. Entry bundle 295.7 KiB against a 450 KiB limit |
| Chromium E2E job | 10 passed, 0 skipped |
| Compose job | Standalone and development configurations validated |
| Offline grading fixtures | `python3 scripts/eval_domain.py --selftest` checked 23 positive and negative examples |

**Live model evaluation** — The saved full runs scored 20/25 on the v2.0.0 baseline and 22/25 on the v2.1 development build. Input tokens fell from 1,909,641 to 1,020,433 and average task time fell from 55.40 to 31.55 seconds. The remaining three cases passed targeted retests after fixes.

**Scope boundaries**:
- Persistence uses SQLite (`user_version = 6`). Designed for **single-host or trusted-LAN research teams** — do not expose raw HTTP directly to the public internet; use [`deploy/compose.prod-tls.yml`](deploy/compose.prod-tls.yml) for HTTPS termination.
- Upstream external data-lake components include non-commercial academic restrictions; review [`license_info.md`](license_info.md) before enabling `BIOMNI_LOAD_DATALAKE=true` in commercial settings.

---

## License & Acknowledgments

- First-party code is licensed under [Apache-2.0](LICENSE).
- Agent kernel components originate from Stanford [Biomni](https://github.com/snap-stanford/Biomni); see [`NOTICE`](NOTICE) for full attribution.
