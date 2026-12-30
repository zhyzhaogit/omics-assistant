# Omics Assistant v3 architecture and migration

For a fresh deployment, follow the [English](README.en.md#quick-start) or [Chinese](README.md#快速启动) quick start from the extracted workbench ZIP or a source checkout. The root [docker-compose.yml](docker-compose.yml) defines the standalone application, including the web build and execution environments.

## Moving to v3

Omics Assistant is independently maintained and grew out of the Biomni-based workbench. The v3 services run without the upstream Biomni package. The [distribution metadata](pyproject.toml) defines `omics-assistant`, with the version in [omics_assistant/version.py](omics_assistant/version.py). The [source manifest](MANIFEST.in) excludes legacy trees. See [NOTICE](NOTICE) for upstream attribution and modifications.

| Area | Action for maintainers |
| --- | --- |
| Python callers | Point imports for the retained modules at `omics_assistant`. Review code that instantiated Biomni A1 or called upstream tools individually. The v3 workbench starts its agent through the native runtime service. |
| Service entry points | Update source references to [services/agent_runtime/](services/agent_runtime/). Keep `biomni-runtime` as the Compose DNS name and `http://biomni-runtime:8001` as the internal runtime URL. |
| Deployment identity | Preserve `BIOMNI_*`, `VITE_BIOMNI_API_TARGET`, `biomni_session`, `biomni_csrf`, browser storage keys, and existing project IDs such as `biomni-general-biology`. Keep the same local username and user ID mapping when reopening an installation. |
| Skills and data | For a custom catalog, mount the same directory read-only in both `fusion-api` and `biomni-runtime` and set `BIOMNI_KNOW_HOW_DIR` to its shared container path. This replaces the bundled catalog. Replace references to upstream skill IDs with reviewed guides. Supply study files by upload. External datasets require separate access and terms. |

Before upgrading an existing deployment, record its Compose project name, volume mappings, and image versions. Back up the SQLite database and corresponding workspace together while writes are stopped. Test the new services on an isolated copy and verify login, project ownership, file access, and previous runs before switching over. The root Compose stack uses named volumes. A separate development checkout's `.runtime/` directory requires an explicit transfer. Let the [schema migration code](services/fusion_api/app/db/migrations.py) check the database version.

For standalone backups, capture the full `omics-db` and `omics-workspace` volumes together. The database volume includes the optional private recovery directory `/app/db/omics-assistant.sqlite3.inputs`.

For development backups, [backup_dev.py](scripts/backup_dev.py) uses the SQLite online backup API. Pause writes for a consistent snapshot across SQLite and files. Keep the timestamped backup directory outside both the workspace and the private input directory. The default destination is `.runtime/backups/`. The script archives private inputs separately when the directory exists.

1. Stop the services and verify `database_sha256` and `workspace_sha256` in `MANIFEST.txt`. If the manifest lists `inputs_archive`, verify that file against `inputs_sha256` too. A missing or mismatched listed archive makes the backup incomplete.
2. Restore the database under its original name in a clean private database directory. Extract the listed `<database>.inputs.tar.gz` there. For example, `.runtime/db/fusion-dev.sqlite3.inputs/` belongs beside `.runtime/db/fusion-dev.sqlite3`. Keep recovery directories at mode `0700` and files at `0600`.
3. Extract only `workspace.tar.gz` under `.runtime/` to restore `workspace/`. Keep all three components from the same snapshot together when testing the restored copy.

Version 3.1.1 upgrades SQLite schema 6 to 7 on startup. The new `messages.run_id` links each reply to its own report. For existing sessions, the migration links a reply only when its content, session and timestamp identify one completed run and one final answer. Ambiguous messages retain their text. Retry requires the original request settings and input snapshot, which older requests lack. To roll back, restore the database, any private recovery inputs and the workspace from the same backup with the earlier images.

Version 3.3.1 gives configured accounts with non-ASCII usernames distinct default user IDs. If such an account already owns data, verify its existing owner ID before upgrading and set `BIOMNI_LOCAL_USER_ID` in `.env` to that exact ID. Keep any existing explicit ID. Registered accounts and ASCII usernames keep their existing IDs.

Use the v3.3.1 release ZIP with Compose to start the complete workbench. For an isolated upgrade rehearsal, give the copy its own `COMPOSE_PROJECT_NAME` and `BIOMNI_DEV_PORT` before restoring data. For the `omics-trial` example, check the copy's volumes with `docker volume ls --filter label=com.docker.compose.project=omics-trial`.

For custom service deployments from the wheel, install the base package for the API, the `runtime` extra for the agent and the `executor` extra for the Python runner. Use the service commands, persistent paths (including `BIOMNI_FUSION_DB_PATH`), authentication and network settings from [docker-compose.yml](docker-compose.yml). The standalone Python executor image includes `uv`. For a wheel deployment, provide `uv` on the executor service's `PATH` to enable per-project Python package installation. Check `executor.python_package_install_available` in the signed-in capabilities response. R package management requires the R runner.

## Request and execution path

```mermaid
flowchart LR
    Web["fusion_web"] -->|"REST and SSE"| API["fusion-api :8002"]
    API -->|"app-net"| Runtime["biomni-runtime :8001"]
    Runtime -->|"executor-net"| Exec["executor :8010"]
    Exec -->|"R profile"| R["executor-r-base :8011"]
    Exec --> Proxy["egress-proxy :3128"]
    R --> Proxy
```

1. [Fusion API](services/fusion_api/) serves the [React workbench](services/fusion_web/), authenticates users, stores projects and run records in SQLite, and streams events. The default host binding is `127.0.0.1:18002`. See the [event contract](docs/architecture/fusion-event-contracts.md).
2. The [agent runtime](services/agent_runtime/app/native_agent/) connects the configured model to tools and skill documents. The API also routes executor requests through the runtime's `/executor-proxy`.
3. The [executor](services/executor/) runs Python and Bash and routes the R profile to a separate service. Both use the shared workspace on the internal executor network. The [egress proxy](services/egress_proxy/) applies the [outbound allowlist](deploy/egress-allowlist.conf). The API alone mounts the database volume.

   For optional public data lookups, set `BIOMNI_EXECUTOR_ALLOW_SCIENCE_EGRESS=true` and list the exact trusted hosts in `BIOMNI_EGRESS_EXTRA_DOMAINS` (comma-separated, for example `rest.uniprot.org,www.ebi.ac.uk`). Recreate the stack with Compose after editing the project environment. By default analysis workers receive no proxy variables. The proxy validates DNS targets and rejects non-global addresses by default. Use only public identifiers for external requests.
4. The API associates artifacts and reports with their run. Use the run ID and execution records when comparing repeated analyses in one task.

## Deployment settings

Set these options in the repository's local `.env`. The [template](.env.example) shows the provider and resource settings.

| Setting | Purpose |
| --- | --- |
| `BIOMNI_BIND_HOST`, `BIOMNI_DEV_PORT` | Select the host address and port. The default loopback binding limits browser access to the host. |
| `BIOMNI_MAX_GENERATE_CALLS` | Bound model generation calls per turn. |
| `BIOMNI_LLM_TIMEOUT_SECONDS` | Set the model client's request timeout in seconds. The runtime stream has its own timeout. |
| `BIOMNI_MODEL_PROFILES_JSON` | Define [model profiles](omics_assistant/model_profiles.py) for per-run selection. Use `api_key_env` and `base_url_env` to reference settings by name. |
| `BIOMNI_MCP_SERVERS` | Configure [stdio tool servers](services/mcp_registry.py) and their allowed tools. |

## Skills and uploads

The [skill catalog](services/skill_catalog.py) reads the [bundled manifest](omics_assistant/skills/library/catalog.json) and the actual document bytes. It associates recorded provenance with matching paths and SHA-256 digests. Editing a document without updating the manifest yields `content_changed` and removes the prior source and test status.

- [Verify analysis outputs](omics_assistant/skills/library/verification/verify-analysis-outputs/SKILL.md) guides a reviewer through file checks, counts, and a recomputed result.
- [Verify research claims](omics_assistant/skills/library/verification/verify-research-claims/SKILL.md) guides a reviewer through primary sources, denominators, and wording.
- [Evidence synthesis](omics_assistant/skills/library/verification/evidence-synthesis-meta-analysis/SKILL.md) guides review of study independence, compatible effect measures, heterogeneity and missing evidence.

These three verification guides belong to a library of 93 first-party Markdown guides. Each entry names its scope, required inputs and references. The `offline-catalog-tested` status covers catalog identity and access. The [validation report](docs/skill-validation.md) gives the separate results of model trials and numerical checks. Executable stages live in the protocol catalog. Users can provide custom skill text and upload project or task files.

The runtime uses a category summary for large libraries. It searches only the guides enabled for the current user. Selecting a guide in the composer records its identity, and the run records delivered text separately from search matches, omissions and truncated text. After the model reads a matching guide, later turns can refer to a long search result by its ranked IDs. The checkpoint retains the full search result.

New v3.1 approvals bind the run to a digest of its visible catalog. If those versions change, restore the registered files before retrying the approval. Older v1 checkpoints can resume with the available library and lack this digest. To use the original versions for these older runs, resolve their pending approvals before changing catalogs. The API snapshots up to 8 MiB of encoded skill data and reads up to 8 MiB of resources per run. A new installation becomes visible on the next run.

## Control-plane performance

[Run input binding](services/fusion_api/app/run_context.py) hashes each registration once on admission, then the final gate independently verifies the selected bytes. [Run execution](services/fusion_api/app/run_execution.py) handles fresh messages and approval recovery through the same stream consumer. A resumed worker first claims the saved checkpoint in a SQLite transaction. A surviving runtime retires the previous approval wait before the new stream starts.

Before a chat or protocol writes to the session workspace, [input protection](services/fusion_api/app/input_protection.py) keeps private recovery copies of registered files, including unselected drafts, and artifacts selected as inputs. SQLite records the recovery digests for that run. After execution stops, Fusion checks the current registrations and restores damaged or removed files from verified copies. User uploads that replace a draft and explicit deletions take precedence. If termination is uncertain, recovery waits for confirmation.

Check the owning run ID for the outcome. Restoring a changed input raises an integrity error even if the tool reported success. If the run reports `Recovery incomplete`, check the affected inputs against the originals and re-upload verified copies before rerunning. Write results to new paths. A recovery copy serves the current registration and can be retired when the user deletes the file or session.

Each retry starts a new run with its own working directory and Python namespace. Fusion checks the original file IDs, paths and digests, copies those inputs, and restores the conversation prefix and recorded study design. New draft files stay in the session workspace. The retry archives its outputs under the new run ID. Run-specific directories share the owner's tenant permissions.

Cancellation and approval rejection also trigger archival of partial results. If the archive fails, look for the `finalization_failed` event and recover the files from the session's `.scratch/retry-<run_id>/` directory before deleting the session. A successful archive places the outputs under `.artifacts/<run_id>/` and releases the temporary copies.

Event reads enforce ownership in SQL and use bounded pages. Each run worker reuses a thread-local SQLite connection with separate transactions. SSE readers use a separate thread pool and fetch at most 256 persisted events per batch. See the [reproducible Python and Node benchmark](docs/architecture/event-read-benchmark.md) for query-level timings and their scope.

## Protocol methods

The [catalog](services/fusion_api/app/protocol_catalog/catalog.py) defines parameters and stable identifiers. Read the [stage scripts](services/fusion_api/app/protocol_catalog/scripts/) for the calculations behind each label.

| Protocol | Input and method | Interpretation and limits |
| --- | --- | --- |
| Bulk RNA-seq | Align raw counts for two independent groups with at least two samples per group. Compare mean `log2(CPM + 1)` using a two-sided Welch t-test in Python and a pooled two-sample t-test in R. Each engine applies Benjamini–Hochberg adjustment over all features. Python assigns p=1 when either group lacks resolvable variation. R does so for a numerically zero pooled standard error. | Consensus requires both results to meet the thresholds with the same direction. Both tests use the same samples. If both significant sets are empty, the report records `NO_DISCOVERIES` and Jaccard is undefined. Constant effects make Pearson correlation undefined. Paired designs and batch adjustment require a different analysis. |
| Single-cell QC | Filter cells by detected genes, mitochondrial percentage (`pct_counts_mt` in percent), and doublet flags when available. Sum counts by donor, compare donor-level `log2(CPM + 1)` with a two-sided Welch t-test, then adjust across genes with Benjamini–Hochberg. | Each group needs at least two independent donors after filtering. A constant value in either group receives a conservative p-value of 1. The report distinguishes the adjusted p-value count from the count also meeting the effect threshold. |
| Clinical survival | Summarize follow-up and events by arm, estimate Kaplan–Meier curves, and fit a penalized Cox model with the selected covariates using `lifelines` (`penalizer=0.05`). | Use unique patient IDs, positive follow-up, binary events, and complete model fields. A failed fit stops the stage. |
| Compound screening | Filter a local compound table by its target labels and RDKit descriptors. With multiple passing compounds, rank the others by Morgan fingerprint similarity to the first hit. | The input supplies the target labels. Similarity measures structural resemblance. A single hit yields a depiction only, and zero hits yield the screening table alone. |

In the [v3.2.0 synthetic bulk comparison and reproduction guide](docs/skill-validation.md#v320-批量-rna-双引擎合成实验), consensus sensitivity at the default effect cutoff fell from 18.0% in v3.1.1 to 1.9% in the candidate with two samples per group. Both versions detected all simulated signals with four or ten samples per group. The experiment used balanced independent Poisson counts at one signal strength. The sample sizes describe that simulation only.

For single-cell QC, choose distinct donor and condition columns. The QC stage reserves `total_counts`, `n_genes_by_counts`, `pct_counts_mt` and `predicted_doublet` for measurements. Rename a conflicting design column in a working copy before uploading it.

## Run evidence

A shared replay is a revocable, read-only snapshot. Scientist sign-off records a review and a hash tied to the report. Review the study design and results independently.

The scorecard's `execution_evidence` section covers first attempts that reached execution grading. It counts how many passed the other task checks (`results_passed`), had a verified execution receipt (`receipts_verified`), and also met the method check (`methods_verified`). Use `review_tasks` to inspect runs whose results and receipts passed while the expected method could not be confirmed. These tasks still fail the strict gate. Refusal tasks without an execution requirement and requests that failed before grading remain in the overall total.

The [domain grader](scripts/eval_domain.py) checks that the relevant computation succeeded in the same run before publication of the graded result. It checks the R summary and boxplot against their own publication times. The [evaluation record](docs/skill-validation.md) distinguishes first attempts, all attempts, final attempts and tasks that passed every time. Timing and token totals include every attempt. If a generation lacks input or output counts, the runtime retains known counts and sets `token_usage_complete` to false.

The [scorecard comparison](scripts/eval_compare.py) requires matching, valid `grader_sha256` values to report deltas. This digest covers grading and receipt validation code. Token comparisons also require complete usage receipts, matching tasks, inputs and repeat counts, and complete checks. Keep raw scorecards and private evaluation decks outside Git. Choose a separate output path for each comparison.

A [run dossier](services/fusion_api/app/run_evidence.py) includes reports, `environment_lock.json`, and `CHECKSUMS.sha256`. Depending on the execution record, it can also include input files, stage scripts, and outputs. Check the contents before sharing.

The [offline verifier](scripts/replay_dossier.py) recomputes a clinical cohort baseline summary or checks bulk RNA agreement metrics against the two protocol result tables. For a chat using the [survival guide](omics_assistant/skills/library/clinical/survival-analysis-clinical/SKILL.md), it independently reconstructs each risk set, event count, censoring count, survival step and group median from the archived `cohort.csv`. Keep the two output names and columns in the guide. Dossier metadata distinguishes a complete execution record from a replay-ready method. Run `python3 scripts/replay_dossier.py dossier.zip` to perform the check. The verifier reads archived scripts as data. A `verified` result applies only to the returned `scope`. Other outcomes include `incomplete` for missing evidence, `unsupported` for an unrecognized method or script version, and `failed` for invalid archives or mismatched results. Full statistical refits and model conversations fall outside these checks.
