# Omics Assistant v3 · 组学助手

**English** | [中文](README.md)

Omics Assistant is an independent, self-hosted workbench for omics research. Upload study files, inspect the design, and follow Python, Bash, or R execution from a project workspace. Review the code, tables, figures, and run records together before sharing a report.

The [v3.1.1](omics_assistant/version.py) standalone build uses the agent, skill catalog and execution services maintained in this repository.

## Quick start from source

Use a fresh v3 checkout, a running Docker engine with the Compose plugin, and network access for the first build. Run the commands from the directory containing [docker-compose.yml](docker-compose.yml). For an existing installation, read the [upgrade notes](DETAILS.md#moving-to-v3) first.

The release archive `omics-assistant-v3.1.1.zip` includes Compose files for the full workbench. The wheel and Python source distribution package the individual service modules.

### 1. Configure local login and a model

```bash
cp -n .env.example .env
```

Edit `.env` locally. The copy command preserves an existing file. Keep credentials out of Git and issue reports.

**Running a second instance on the same host** — Compose uses `omics-assistant` as the default project name. Reusing that name shares the existing services and volumes. Set an unused project name and port in the second checkout's `.env`, for example `COMPOSE_PROJECT_NAME=omics-trial` and `BIOMNI_DEV_PORT=18012`. Run the start, status and stop commands from that checkout and use its port in both URLs.

- Keep `BIOMNI_AUTH_MODE=local`. Choose `BIOMNI_LOCAL_USERNAME` and set a nonempty `BIOMNI_LOCAL_PASSWORD`. The template enables self-registration. Set `BIOMNI_ALLOW_REGISTER=false` for a private account.
- In `.env`, enable one provider from the [template](.env.example). Set `BIOMNI_SOURCE`, `BIOMNI_LLM_MODEL`, and the provider credentials. Choose a model that supports tool calls. For an OpenAI-compatible endpoint, use `BIOMNI_SOURCE=Custom`, `BIOMNI_CUSTOM_BASE_URL`, and `BIOMNI_CUSTOM_API_KEY`.
- The default R executor includes base R. To preinstall DESeq2, edgeR, and limma, set `BIOMNI_EXECUTOR_R_DOCKERFILE=docker/standalone/Dockerfile.executor-r-omics` before building.

### 2. Build and start the workbench

```bash
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml up --build -d
docker compose -f docker-compose.yml ps
```

Wait for all five services to report `healthy`. Open `http://127.0.0.1:18002/health` and look for `{"status":"ok","service":"omics-assistant-api"}`. This checks the API process. Open `http://127.0.0.1:18002/app/` and sign in with the local account. If the port is busy, set `BIOMNI_DEV_PORT` to a free port, repeat the startup step, and use that port in both URLs.

### 3. Check an upload

In a project, attach [counts.csv](examples/rna_seq_mini/counts.csv) and [metadata.csv](examples/rna_seq_mini/metadata.csv) to a message. Ask the model to match the count columns to the `sample` field, report any missing or duplicate IDs, and count samples by `condition`.

The example has **20 genes and 6 matching sample IDs**, with 3 `control` and 3 `treated` samples. Check the trace against those counts. If login works but the request fails, check the model name, credentials, and endpoint reachability from the runtime container.

### 4. Stop the services

```bash
docker compose -f docker-compose.yml stop
```

The database, workspace, project packages, and executor state use named volumes. Removing volumes deletes their contents.

## Workflows and limits

- **Projects and tasks** — Use chat or the guided study form to inspect uploads and specify comparisons. Check sample independence, pairing, and batch effects before approving a plan. Model requests can send research context to the configured provider.
- **Attachments and retries** — Attaching files from the project home page starts a new task. Uploads keep the existing file on a name conflict by default. Retrying a message restores its inputs, study design and earlier conversation. Your draft stays available for the next turn. If an input has changed, select the current files and start a new analysis.
- **Protocols** — Open `/app/protocols` for staged workflows. The bulk RNA protocol compares a Python normal approximation and an R pooled two-sample t-test on `log2(CPM + 1)` for independent groups. Installing additional R packages does not change the protocol. See [methods and input limits](DETAILS.md#protocol-methods).
- **Skills** — Search 93 first-party guides in English or Chinese at `/app/skills`. Review input requirements, versions and references, add your own instructions, and select guides in the composer or let the assistant search. Run dossiers identify the text and resources actually delivered. See the [mapping of all 92 historical entries](docs/skill-coverage.tsv) and [validation results](docs/skill-validation.md).
- **Review** — Open a report from the reply that produced it to inspect the run, scientist sign-off and dossier. Share a revocable read-only snapshot or export a dossier. SHA-256 checksums let you compare archived files with the manifest. Review the [scope of replay](DETAILS.md#run-evidence) before interpreting a verification result.

## Moving from Biomni

The v3 Python distribution is `omics-assistant`. Its import namespace is `omics_assistant`. The runtime source moves to `services/agent_runtime/` while Compose uses `biomni-runtime`. Keep existing `BIOMNI_*` settings, cookies, and project IDs. The standalone stack uses uploads without automatically fetching a data lake. The v3 distribution excludes the legacy Biomni package, environment scripts, and upstream skill collection.

Omics Assistant grew out of a workbench based on Stanford's [Biomni](https://github.com/snap-stanford/Biomni). The Biomni Team retains credit for upstream work. See the [Apache-2.0 license](LICENSE), [modified-source notices](NOTICE), and [data and third-party terms](license_info.md).

[Architecture and migration](DETAILS.md) · [Design](DESIGN.md) · [Contributing](CONTRIBUTING.md)
