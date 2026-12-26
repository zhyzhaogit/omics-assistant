# Omics Assistant legacy Shadow stack

The [Shadow Compose file](../docker-compose.fusion.yml) supports legacy automation under the `legacy-shadow` profile. Keep this stack stopped while the portable stack is running. For normal development, follow the [development deployment guide](../deploy/README.md).

## Services and workspace

| Service | Health check location |
| --- | --- |
| `fusion-api` | Host `127.0.0.1:8002/health` |
| `biomni-runtime` | Inside the runtime container at `127.0.0.1:8001/health` |
| `executor` | Host `127.0.0.1:8010/health` |
| `executor-r-base` | Host `127.0.0.1:8011/health` |

The services mount `BIOMNI_SHADOW_WORKSPACE` (default `.runtime/legacy-shadow-workspace`) at `/app/workspace`. Fusion API stores its SQLite database at `/app/workspace/fusion.sqlite3`. The runtime mounts its data directory read-only.

## Full product smoke check

The [Shadow smoke script](../scripts/smoke/fusion_stack.py) replaces the former `smoke_stack` entry point. Set `--workspace-root` to the host path of the Shadow workspace. The `--full-product` preset checks upload, executor execution, the executor streaming path, the R profile, SSE persistence, artifact access and the React UI.

Expected result: all seven checks are `true`:

```json
{
  "fusion_upload_ok": true,
  "executor_ok": true,
  "executor_stream_ok": true,
  "r_base_executor_ok": true,
  "fusion_sse_ok": true,
  "fusion_artifact_ok": true,
  "fusion_ui_ok": true
}
```

## Docker space audit

The [read-only audit](../services/fusion_api/app/docker_space_audit.py) entry point is `python3 -m services.fusion_api.app.docker_space_audit`. Its report includes `No deletion has been performed` and `Requires confirmation`. It lists cleanup candidates such as `docker builder prune -af` for review.

Do not prune volumes. Do not remove running biomni or Shadow containers during validation.
