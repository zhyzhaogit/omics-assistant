<div align="center">

# Omics Assistant · 组学助手 `v2.0.0`

**English** | [中文说明](README.md)

[![CI](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](docker/standalone/requirements-runtime.txt)
[![React 19](https://img.shields.io/badge/Frontend-React%2019%20%2B%20Vite-61DAFB?logo=react&logoColor=black)](services/fusion_web/package.json)
[![Docker Compose](https://img.shields.io/badge/Deploy-Docker%20Compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)

**A reproducible scientific computing workbench for bioinformatics and tabular data analysis**
Upload raw data files and describe your analysis in natural language. The agent inspects real files first, clarifies only when experimental design or statistical validity depends on it, runs Python / Bash / R code inside isolated containers, and delivers reports, figures, reproducible scripts, and SHA-256 verified provenance dossiers.

</div>

<p align="center">
  <img src="docs/assets/workbench-preview.png" alt="Omics Assistant v2.0.0 workbench showing botanical-teal mineral paper theme, TCGA-LUAD survival report, multi-tab docked viewer, SHA-256 checksums, and live executor telemetry" width="960" />
</p>

> **Scope (v2.0.0 GA)**: An original reproducible multi-omics scientific workbench featuring **Study Hub & Guided Study Launchpad**, deterministic statistical/QC gates across **Bulk RNA-seq, scRNA-seq, Clinical Cox/KM Survival, and Proteomics/Metabolomics**, **Memory-backed Adversarial Critic (`CriticAgent × ScientificMemories`)**, **Cryptographic PI Scientist Sign-off & Artifact Immutability**, **20,000+ row Virtualized Result Table Explorer**, **RDKit 2D Molecule & Druglikeness Studio**, and **Executable Multi-Stage Research Protocols (`/app/protocols`)**.

---

## Architecture

Four decoupled services communicating over HTTP and SSE:

```mermaid
flowchart TB
    Web["React 19 / Vite SPA<br/>(services/fusion_web/)"]
    Api["Fusion API Control Plane<br/>(services/fusion_api/, :8002 -> host 18002)<br/>Auth / SQLite / SSE / Artifact Hashing / ZIP Dossier"]
    Runtime["Biomni A1 Runtime<br/>(services/biomni_runtime/, :8001)<br/>Task Reasoning / Tool Loop / Event Adapter / MCP Context"]
    PyExec["Python / Bash Executor<br/>(services/executor/, :8010)<br/>Process-Group Kill / 2C·3G·128PID / Durable Stop Proof"]
    RExec["R / Bioconductor Executor<br/>(services/executor/, :8011)<br/>Optional DESeq2 / edgeR / limma Image"]

    Web -- "REST + SSE" --> Api
    Api -- "HTTP Stream" --> Runtime
    Runtime -- "Isolated Exec API" --> PyExec
    PyExec -- "Profile Route" --> RExec
```

### Upstream Biomni vs. Custom Engineering Boundary

| Layer | Path | Ownership & Scope |
| --- | --- | --- |
| **Upstream Agent Kernel** | `biomni/` | Incorporates Stanford [Biomni](https://github.com/snap-stanford/Biomni) (Apache-2.0) with original authorship, namespace, and license retained (see [`NOTICE`](NOTICE)); augmented with provenance tracking, statistical-honesty guardrails, and governance contracts |
| **Decoupled Control Plane & UI** | `services/fusion_api/`, `services/fusion_web/` | **Custom**: FastAPI control plane (auth, SQLite schema versioning, SSE streaming, SHA-256 artifact reconciliation, ZIP dossier export) and React 19 / Vite three-pane workbench |
| **Isolated Sandbox & Lifecycle** | `services/executor/`, `docker/standalone/` | **Custom**: separate Python/Bash and optional Bioconductor R containers with resource quotas (2C / 3G / 128 PID), process-group timeout kills, and durable stop proofs |
| **Runtime Bridge & MCP Tools** | `services/biomni_runtime/`, `services/mcp_registry.py`, `services/chem_mcp.py` | **Custom**: runtime bridge, whitelisted stdio MCP registry, RDKit drug-likeness screening, and ChEMBL / PubChem MCP server |
| **Tests, Smoke & Agent Eval** | `tests/`, `scripts/eval_domain.py`, `scripts/smoke_dev_stack.py` | **Custom**: 1,603 Python offline tests (including 7 headless Chrome E2E tests), 303 frontend Vitest tests, 12/12 standalone smoke test, and 22-task end-to-end domain eval suite (self-healing & anti-hallucination) |

---

## Quick Start (Build from Scratch)

No prebuilt private images or 14 GB external data lake are required using the root [`docker-compose.yml`](docker-compose.yml).

### 1. Configure `.env`

```bash
cp -n .env.example .env
```

Edit `.env` and set at least:
- **Local password**: set `BIOMNI_LOCAL_PASSWORD` (no fallback password).
- **LLM credentials**: configure one provider — e.g., `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or OpenAI-compatible `BIOMNI_SOURCE=Custom` + `BIOMNI_CUSTOM_BASE_URL` + `BIOMNI_CUSTOM_API_KEY` + `BIOMNI_LLM_MODEL`.

<details>
<summary>Optional toggles (lightweight startup / turn budget / Bioconductor R / MCP servers)</summary>

| Variable | Default | Purpose |
| --- | --- | --- |
| `BIOMNI_LOAD_DATALAKE` | `false` | Keep `false` for fast cold startup directly on uploaded files; set `true` to load the ~14 GB upstream data lake |
| `BIOMNI_MAX_GENERATE_CALLS` | `50` | Maximum LLM generation turns per user message (`50` in `docker-compose.yml`, paired with context compaction and stuck-loop guard) |
| `BIOMNI_LLM_TIMEOUT_SECONDS` | `180` | Per-request LLM HTTP timeout in seconds; paired with bounded transient stream retries (`BIOMNI_LLM_MAX_RETRIES`, default `3`) for upstream 5xx/disconnect recovery |
| `BIOMNI_EXECUTOR_R_DOCKERFILE` | `docker/standalone/Dockerfile.executor-r-base` | Set to `docker/standalone/Dockerfile.executor-r-omics` for a Bioconductor R image with `DESeq2`, `edgeR`, `limma`, `ggplot2`, and `pheatmap` |
| `BIOMNI_MCP_SERVERS` | empty | Administrator-defined stdio MCP server JSON list (e.g. built-in ChEMBL/PubChem + RDKit server [`services/chem_mcp.py`](services/chem_mcp.py)), validated and exposed via [`services/mcp_registry.py`](services/mcp_registry.py) |
| `BIOMNI_MODEL_PROFILES_JSON` | empty | Server-allowlisted multi-model profile JSON (e.g. `Fast` / `Standard` / `Deep`) supporting `api_key_env` / `base_url_env` indirection for safe per-run model switching in the composer |
| `BIOMNI_BIND_HOST` | `127.0.0.1` | Host bind interface; set to `0.0.0.0` to allow access from other devices on a trusted LAN (`http://<LAN-IP>:18002`) |

</details>

### 2. Build and Launch

```bash
docker compose up --build -d
docker compose ps
curl --fail http://127.0.0.1:18002/health
```

### 3. Open and Try the Sample Dataset

- **Web UI**: `http://127.0.0.1:18002/app/`
- **Sample dataset**: upload [`examples/rna_seq_mini/counts.csv`](examples/rna_seq_mini/counts.csv) and [`examples/rna_seq_mini/metadata.csv`](examples/rna_seq_mini/metadata.csv) (20 genes × 6 samples; see [`examples/rna_seq_mini/README.md`](examples/rna_seq_mini/README.md)) to reproduce the differential expression and volcano plot flow shown above.
- **Smoke test**: `python3 scripts/smoke_dev_stack.py`
- **Stop stack**: `docker compose down` (add `-v` only to wipe persistent volumes).

> Bound to `127.0.0.1:18002` by default (`BIOMNI_BIND_HOST` / `BIOMNI_DEV_PORT`). Intended for single-user or trusted LAN research environments; **do not expose directly to the public internet**.

---

## Key Capabilities & Boundaries

- **Data-first clarification & statistical honesty**: inspects uploaded files before proposing plans; prompts briefly only when metadata/design clarity affects validity; degrades honestly to descriptive statistics on completely confounded designs rather than fabricating p-values or FDR.
- **Execution isolation, mutable project overlays & reliable cancellation**: container-level resource limits (`2 CPU / 3 GiB / 128 PID`, single-threaded BLAS cap, concurrency limit `2`, pre-run free-disk check) with **real-time bounded Python streaming output**, `SystemExit`-safe persistent namespaces, `ARG_MAX`-safe large scripts, pooled stdio MCP sessions, and `chem_mcp` 429/5xx retries; every project gets an isolated persistent **Python (`uv` overlay) + R (Posit P3M `trixie` CRAN / Bioconductor precompiled binaries)** environment (default 2 GiB quota on the `omics-envs` volume) with **real-time SSE streaming install logs**, one-click overlay reset, and **HITL package-install approval** (`RequestPackageInstall`); the control plane uses incremental SSE reads, SQL aggregation, and Cartesian-free session queries, while the runtime adds `ToolRetriever` caching/usage accounting and LRU/TTL eviction; cancellation kills the process group with a durable stop proof, paired with restart fences and `rAF`-coalesced frontend streaming with bounded SSE auto-reconnect.
- **Reproducible provenance**: preserves the final runnable script alongside skill/environment hashes and artifact SHA-256 checksums; sealed run dossier ZIPs include `environment_lock.json` locking installed Python/R overlay packages plus shareable replay views.
- **Boundaries**: SQLite persistence managed with `user_version` (currently `v5`), segmented across `app-net` and `executor-net` with non-root `1000:1000` `fusion-api` & `biomni-runtime` containers blocking lateral executor access to the control plane (not a multi-tenant public SaaS); local development with prebuilt images + read-only data lake uses [`deploy/compose.dev.yml`](deploy/compose.dev.yml) (see [`deploy/README.md`](deploy/README.md)).

---

## Verification & Live Evaluation

See [benchmark-eval-2026-12-05.md](docs/benchmark-eval-2026-12-05.md) and [benchmark-eval-2026-12-02.md](docs/benchmark-eval-2026-12-02.md) for full scorecards:

| Check | Command | Observed Result |
| --- | --- | --- |
| Standalone stack E2E smoke test (live LLM) | `python3 scripts/smoke_dev_stack.py` | **12/12 passed** (0 skipped) |
| 22-task Agent Eval suite (core / traps / self-heal / RDKit) | `python3 scripts/eval_domain.py` | **21/22 (95.5%)** full run (`corrupted_csv` honest refusal re-verified **1/1** after grader alignment), Core **9/9**, Self-Heal **3/3**, RDKit Pharma **3/3**, token & retry telemetry |
| Python offline test suite | `BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q` | Covers API, runtime, executor, mutable overlays, HITL, multi-omics governance & PI sign-off, virtualized tables, Protocols, dual-network security, RDKit, and MCP registry (**1,603 passed** locally including 7 headless Chrome E2E tests; 430 files Ruff clean; green in GitHub Actions CI) |
| Heavy bioinformatics streaming install stress test | `POST /api/v1/projects/{id}/packages/stream` | Bioconductor **`limma 3.66.0`**: **16.84s** (46 live chunks); Python **`lifelines 0.30.3`** (22 pkgs): **11.9s** (44 live chunks, `336 MB / 2 GiB`); both verified with live statistical runs and `environment_lock.json` |
| Frontend typecheck, unit tests & production bundle | `npm --prefix services/fusion_web run typecheck && npm --prefix services/fusion_web test && npm --prefix services/fusion_web run build` | Zero TS errors, **36 test files / 303 tests** passed, chunk-split Vite build |

---

## Repository Layout

| Path | Description |
| --- | --- |
| [`services/fusion_web/`](services/fusion_web/) | React 19 / Vite / Zustand workbench & Vitest tests |
| [`services/fusion_api/`](services/fusion_api/) | FastAPI control plane (auth, sessions, SQLite, SSE, artifacts, governance) |
| [`services/biomni_runtime/`](services/biomni_runtime/) | Biomni A1 runtime wrapper, execution bridge, and provenance guardrails |
| [`services/executor/`](services/executor/) | Isolated Python / Bash / R execution service with resource limits |
| [`services/mcp_registry.py`](services/mcp_registry.py) | Generic stdio MCP configuration parser, whitelist validation, and runtime invocation helpers |
| [`services/chem_mcp.py`](services/chem_mcp.py) | RDKit drug-likeness (Lipinski / QED / TPSA / Morgan Tanimoto / 2D grids) and ChEMBL/PubChem MCP server |
| [`biomni/`](biomni/) | Upstream Biomni A1 agent kernel, runtime adapter, contracts, and reporting |
| [`docker/standalone/`](docker/standalone/) | From-scratch Dockerfiles (including optional `Dockerfile.executor-r-omics`) |
| [`deploy/`](deploy/) | Local dev Compose setup reusing prebuilt images & read-only data lake (`compose.dev.yml`) |
| [`examples/rna_seq_mini/`](examples/rna_seq_mini/) | Minimal 20-gene × 6-sample RNA-seq dataset for quick end-to-end verification |
| [`tests/`](tests/) | Offline Python unit and regression tests |
| [`docs/`](docs/README.md) | Architecture contracts, evaluation reports, and documentation index |

---

## Acknowledgments & License

- Incorporates upstream software from Stanford [Biomni](https://github.com/snap-stanford/Biomni) under the Apache-2.0 License; see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
- External upstream data lake components include non-commercial / academic license restrictions; inspect [`license_info.md`](license_info.md) and [`docs/product-rebrand-2026-10-19.md`](docs/product-rebrand-2026-10-19.md) before any commercial use.
