# Biomni Fusion Shadow Runtime Runbook

This stack is additive. It does not replace the existing Gradio service on port 7860.

## Services

- Existing service: `biomni` on `7860`, unchanged.
- Shadow runtime service: `biomni-runtime-shadow` on `8001`.

## Build and start

```bash
cd /home/zzy/biomni
sg docker -c 'docker compose -f docker-compose.fusion.yml build biomni-runtime'
sg docker -c 'docker compose -f docker-compose.fusion.yml up -d biomni-runtime'
```

## Health check

```bash
curl -sS http://127.0.0.1:8001/health
curl -sS -I http://127.0.0.1:7860 | head -5
```

Expected runtime response:

```json
{"status":"ok","service":"biomni-runtime"}
```

The 7860 check confirms the legacy fallback is still reachable.

## Stop shadow stack only

```bash
cd /home/zzy/biomni
sg docker -c 'docker compose -f docker-compose.fusion.yml down'
```

## Notes

- `/home/zzy/biomni/data` is mounted read-only into the runtime service.
- `/home/zzy/biomni/workspace` is mounted read-write for session workspace output.
- The runtime uses existing `BIOMNI_*` environment variables from `.env`.
- `OPENAI_API_KEY` may still be used by lower-level OpenAI-compatible SDKs, but this runtime preserves Biomni's custom endpoint variables.

## Full product smoke check

Use the full product smoke preset before claiming the shadow stack is ready for user testing. It exercises the Fusion upload path, executor service, executor streaming path, R executor profile, SSE persistence, artifact listing/preview/content, and the React UI route.

```bash
cd /home/zzy/biomni/src
uv run --with playwright --with fastapi --with httpx \
  python -m services.fusion_api.app.smoke_stack \
  --fusion-url http://127.0.0.1:8002 \
  --executor-url http://127.0.0.1:8010 \
  --r-base-url http://127.0.0.1:8011 \
  --workspace-root /home/zzy/biomni/workspace \
  --full-product
```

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

## Safe Docker space cleanup

When disk pressure is high, prefer build-cache cleanup first. It does not remove running containers, named images, or volumes, but later image builds may be slower.

```bash
docker system df
docker builder prune -af
docker image prune -f
```

Do not prune volumes unless the workspace/database retention impact has been explicitly reviewed. Do not remove running biomni, biomni-runtime-shadow, biomni-fusion-api-shadow, biomni-executor-shadow, or biomni-executor-r-base-shadow containers during shadow validation.

Before proposing image/container removal, generate a non-destructive audit report:

```bash
cd /home/zzy/biomni/src
python3 -m services.fusion_api.app.docker_space_audit
```

The audit is read-only and should state `No deletion has been performed` and `Requires confirmation` before listing stopped containers or unused images.
