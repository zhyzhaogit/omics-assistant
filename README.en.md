# Omics Assistant · 组学助手

**English** | [中文说明](README.md)

**Omics Assistant** is a reproducible scientific computing workbench for bioinformatics and general tabular data analysis. Upload raw data files and describe your analysis in natural language: the agent inspects your real files first, clarifies only when experimental design or statistical validity depends on it, executes Python / Bash / R code inside isolated containers, and delivers reports, plots, reproducible scripts, and provenance dossiers.

> Scope: supports multi-omics and general tabular analysis (**bulk RNA-seq** currently has the strongest end-to-end validation; other omics and tabular workflows run through the general execution and artifact-reconciliation boundary).

---

## Architecture

Four decoupled FastAPI/Vite services communicating over HTTP and SSE (`docker-compose.yml`):

```text
React 19 / Vite SPA (services/fusion_web/)
    │  REST + SSE event stream
    ▼
Fusion API Control Plane (services/fusion_api/, :8002 -> host 18002)
    │  auth / sessions / SQLite / artifact hashing / dossier export
    ▼
Biomni A1 Runtime (services/biomni_runtime/, :8001)
    │  task understanding / tool loop / Fusion event adapter
    ▼
Python & R Executors (services/executor/, :8010 & :8011)
       process-group isolation / resource quotas / durable stop proof
```

---

## Quick Start (Build from Scratch)

No prebuilt private images or 14 GB external data lake are required.

### 1. Configure `.env`

```bash
cp -n .env.example .env
```

Edit `.env` and set at least:
- **Local password**: set `BIOMNI_LOCAL_PASSWORD` (no fallback password).
- **LLM credentials**: configure one provider — e.g., `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or OpenAI-compatible `BIOMNI_SOURCE=Custom` + `BIOMNI_CUSTOM_BASE_URL` + `BIOMNI_CUSTOM_API_KEY` + `BIOMNI_LLM_MODEL`.

Optional toggles in `.env`:
- `BIOMNI_LOAD_DATALAKE=false` (default): fast lightweight startup without downloading the ~14 GB upstream Biomni data lake; analyze uploaded files directly.
- `BIOMNI_MAX_GENERATE_CALLS=20`: configurable LLM turn budget per message (default `20` in `docker-compose.yml`, `10` in unit runtime).
- `BIOMNI_EXECUTOR_R_DOCKERFILE=docker/standalone/Dockerfile.executor-r-omics`: optional Bioconductor R executor adding `DESeq2`, `edgeR`, `limma`, `ggplot2`, `pheatmap`, and `data.table`.
- `BIOMNI_MCP_SERVERS`: optional JSON configuration (list or `{name: spec}` map) for external stdio MCP servers validated via [`services/mcp_registry.py`](services/mcp_registry.py).

### 2. Build and Launch

```bash
docker compose up --build -d
docker compose ps
curl --fail http://127.0.0.1:18002/health
```

### 3. Open and Verify

- **Web UI**: `http://127.0.0.1:18002/app/`
- **Sample dataset**: upload [`examples/rna_seq_mini/counts.csv`](examples/rna_seq_mini/counts.csv) and [`examples/rna_seq_mini/metadata.csv`](examples/rna_seq_mini/metadata.csv) (see [`examples/rna_seq_mini/README.md`](examples/rna_seq_mini/README.md)).
- **Smoke test**: `python3 scripts/smoke_dev_stack.py`
- **Stop stack**: `docker compose down` (add `-v` only if you want to remove named volumes).

> Bound to `127.0.0.1:18002` by default (`BIOMNI_BIND_HOST` / `BIOMNI_DEV_PORT`). Intended for single-user or trusted LAN research environments; **do not expose directly to the public internet**.

---

## Key Capabilities & Boundaries

- **Data-first clarification & statistical honesty**: inspects uploaded files before proposing plans; prompts briefly only when metadata/design clarity affects correctness; degrades honestly to descriptive statistics when conditions and batches are completely confounded instead of fabricating p-values or FDR.
- **Execution isolation & reliable cancellation**: container-level limits (`2 CPU / 3 GiB / 128 PID`, concurrency limit `2`, pre-run free-disk check); cancellation kills the entire process group and persists a durable stop proof.
- **Reproducible provenance**: hashes skill selections, environment fingerprints, and generated artifacts; exports sealed run dossiers as ZIP archives.
- **Boundaries**: SQLite persistence managed with `user_version`; local development with prebuilt images + read-only data lake uses [`deploy/compose.dev.yml`](deploy/compose.dev.yml) (see [`deploy/README.md`](deploy/README.md)).

---

## Repository Layout

| Path | Description |
| --- | --- |
| [`services/fusion_web/`](services/fusion_web/) | React 19 / Vite / Zustand workbench & Vitest tests |
| [`services/fusion_api/`](services/fusion_api/) | FastAPI control plane (auth, sessions, SQLite, SSE, artifacts, governance) |
| [`services/biomni_runtime/`](services/biomni_runtime/) | Biomni A1 runtime wrapper, execution bridge, and provenance guardrails |
| [`services/executor/`](services/executor/) | Isolated Python / Bash / R execution service with resource limits |
| [`services/mcp_registry.py`](services/mcp_registry.py) | Generic stdio MCP configuration parser & invocation helper |
| [`biomni/`](biomni/) | Upstream Biomni A1 agent kernel, runtime adapter, contracts, and reporting |
| [`docker/standalone/`](docker/standalone/) | From-scratch Dockerfiles (including optional `Dockerfile.executor-r-omics`) |
| [`examples/rna_seq_mini/`](examples/rna_seq_mini/) | Minimal 20-gene × 6-sample RNA-seq dataset for quick end-to-end verification |
| [`tests/`](tests/) | Offline Python unit and regression tests |
| [`docs/`](docs/README.md) | Architecture contracts, evaluation reports, and documentation index |

---

## Local Verification (Offline Gate)

```bash
# Python offline suite (no live LLM or Docker required)
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q

# Frontend checks & production bundle
npm --prefix services/fusion_web run typecheck
npm --prefix services/fusion_web test
npm --prefix services/fusion_web run build
```

---

## Acknowledgments & License

- Incorporates upstream software from Stanford [Biomni](https://github.com/snap-stanford/Biomni) under the Apache-2.0 License; see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
- External upstream data lake components include non-commercial / academic license restrictions; inspect [`license_info.md`](license_info.md) and [`docs/product-rebrand-2026-10-19.md`](docs/product-rebrand-2026-10-19.md) before any commercial use.
