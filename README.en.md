# Omics Assistant · 组学助手

**English** · [中文](README.md)　 [![CI](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml)

**A self-hosted workbench for omics research.** Upload study files, ask a question in English or Chinese, and follow the Python, R and Bash execution logs. Each report links back to the run that produced it, so you can check the inputs, code and figures together.

[Download v3.3.0](https://github.com/zhyzhaogit/omics-assistant/releases/tag/v3.3.0) · [36-second demo](#demo) · [Quick start](#quick-start) · [Upgrade](DETAILS.md#moving-to-v3) · [Benchmark](docs/benchmark-tables.md)

![Workbench example with an analysis conversation, a survival curve preview, execution steps and output files](docs/assets/workbench-preview.png)

## From a question to a report

- **Check the study design** — Attach files in a project or use the guided form to review groups, pairing and batch effects.
- **Choose a method** — Search 93 guides in English or Chinese under Skills. Inspect requirements, versions and references, or ask the assistant to find a guide.
- **Run a fixed workflow** — Open Protocols to follow each stage and inspect its execution record and outputs.
- **Review or share results** — Open the report from its reply. Inspect code, figures and sign-off records, export a dossier or share a revocable read-only snapshot.

**New in v3.3.0** · Upload files directly from the project home page or try the six-sample example. Choose **Edit first** to check the attachments and adjust the question before sending. [Benchmark data](docs/benchmark-tables.md) · [Public dataset replay](docs/public-growth-deck.md) · [Release notes](https://github.com/zhyzhaogit/omics-assistant/releases/tag/v3.3.0)

## Quick start

Install Docker with the Compose plugin. The first build needs network access. Download the [full workbench ZIP](https://github.com/zhyzhaogit/omics-assistant/releases/download/v3.3.0/omics-assistant-v3.3.0.zip), extract it and open the directory containing [docker-compose.yml](docker-compose.yml). The wheel and Python source distribution package the individual service modules.

> **Existing installation?** Compose reuses the services and volumes of a project with the same name. Before upgrading, pause writes and back up the database and workspace volumes together, including the `.inputs` directory beside the database. To test a second instance, set both a unique project name and a free port in its `.env`, for example `COMPOSE_PROJECT_NAME=omics-trial` and `BIOMNI_DEV_PORT=18012`. The default project name is `omics-assistant`.

### 1. Configure an account and model

```bash
cp -n .env.example .env
```

Edit your local `.env` and keep `BIOMNI_AUTH_MODE=local`. Keep passwords and keys private. Model requests may send study context to your configured provider.

- **Login** — Set `BIOMNI_LOCAL_USERNAME` and a nonempty `BIOMNI_LOCAL_PASSWORD`. Registration is enabled by default. For personal use, set `BIOMNI_ALLOW_REGISTER=false`.
  - **v3.3.0 release** — Use ASCII for the configured account’s username, email and password and for registered users’ usernames to avoid HTTP 500 at login.
  - **Builds from `main`** — Non-ASCII characters are supported. Enter credentials exactly, including spaces and special characters.
- **Model** — Choose a provider in the [template](.env.example) and a model with tool support. Set `BIOMNI_SOURCE`, `BIOMNI_LLM_MODEL` and the provider credentials.
- **OpenAI-compatible endpoint** — Set `BIOMNI_SOURCE=Custom`, `BIOMNI_CUSTOM_BASE_URL` and `BIOMNI_CUSTOM_API_KEY`.

The default R executor includes base R. To preinstall DESeq2, edgeR and limma, set `BIOMNI_EXECUTOR_R_DOCKERFILE=docker/standalone/Dockerfile.executor-r-omics` before building.

### 2. Start the workbench

```bash
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml up --build -d
docker compose -f docker-compose.yml ps
```

Once all five services report `healthy`, open the [local workbench](http://127.0.0.1:18002/app/) and sign in. The [health endpoint](http://127.0.0.1:18002/health) should return `{"status":"ok","service":"omics-assistant-api"}`. If you changed the port, replace `18002` in both links.

## Demo

Follow two CSV files from upload to chart preview, report review and ZIP export. This recording uses the v3.2.0 workbench with wait times shortened.

![36-second walkthrough of file upload, sample checks, totals, grouped bar chart and dossier export](docs/assets/workbench-demo.gif)

### Try it yourself

Select **Edit first** on the project home page. A new task opens with [counts.csv](examples/rna_seq_mini/counts.csv) and [metadata.csv](examples/rna_seq_mini/metadata.csv) attached. Replace the suggested question with the following and send it.

> Use Python to read counts.csv and metadata.csv. Check that sample IDs match one-to-one. Report the number of genes and samples, any duplicate or missing IDs, and the sample count for each condition.

**Expected result** · 20 genes, 6 samples, 3 per group (`control` and `treated`). All sample IDs match with no duplicates or omissions. Expand the execution log to check which files the code read and how it counted samples.

To reproduce the chart in the demo, use this prompt with the same files. Click a filename to preview the result, then open Review under the reply to inspect the report and export the dossier.

> Use Python to check sample IDs and groups across the two files. Sum the counts per sample. Export totals.csv (sample, condition, total) and a bar chart colored by group as totals.png. Briefly explain the results.

Summing the raw counts across the 20 example genes should give **26,105** for `ctrl_1` and **28,840** for `treat_1`.

If login works but the request fails, check the model name, credentials and endpoint connectivity from the runtime container.

## Using the workbench

- **Attachments and retries** — Adding files from the project home page starts a task. Uploads preserve existing files on name conflicts by default. A retry restores the original inputs, design and conversation. If a file changed, select the current inputs and start a new analysis.
- **Methods and limits** — The bulk RNA protocol uses the same two independent groups and `log2(CPM + 1)` for a two-sided Welch t-test in Python and a pooled two-sample t-test in R. Each engine applies BH correction across all features. With two samples per group, consensus sensitivity fell from 18.0% to 1.9% in the synthetic experiment. [Methods](DETAILS.md#protocol-methods) · [Experiment and limitations](docs/skill-validation.md)
- **Run evidence** — Dossiers record which guides and resources the assistant read. SHA-256 checksums let you compare archived files against the manifest. See the [scope of independent replay](DETAILS.md#run-evidence).
- **Stopping services** — Run `docker compose -f docker-compose.yml stop` from the same directory. Named volumes hold the database, workspace, project packages and executor state. Removing volumes deletes their contents.

## Origins and license

The v3 Python distribution is `omics-assistant`. Its import namespace is `omics_assistant`. The runtime source moves to `services/agent_runtime/` while Compose uses `biomni-runtime`. Keep existing `BIOMNI_*` settings, cookies, and project IDs. The standalone stack uses uploads without automatically fetching a data lake. The v3 distribution excludes the legacy Biomni package, environment scripts, and upstream skill collection.

Omics Assistant is independently maintained and grew out of a workbench based on Stanford's [Biomni](https://github.com/snap-stanford/Biomni). Version 3 runs without installing Biomni. The model integration and cBioPortal client adapt upstream code credited to the Biomni Team. See the [Apache-2.0 license](LICENSE), [modified-source notices](NOTICE), and [data and third-party terms](license_info.md).

[Mapping of the 92 historical skill entries](docs/skill-coverage.tsv) · [Architecture and migration](DETAILS.md) · [Design](DESIGN.md) · [Contributing](CONTRIBUTING.md)

## Feedback

Report ordinary bugs and request features through [GitHub Issues](https://github.com/zhyzhaogit/omics-assistant/issues/new/choose). For vulnerabilities or suspected data exposure, follow [SECURITY.md](SECURITY.md) to report privately. Keep vulnerability details, credentials, session cookies, share links and patient identifiers out of public posts.
