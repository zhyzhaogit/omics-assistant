from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from services.executor.app.smoke import DEFAULT_BASE_URL as DEFAULT_EXECUTOR_URL
from services.executor.app.smoke import run_executor_smoke
from services.executor.app.smoke import run_executor_stream_smoke
from services.executor.app.smoke import run_r_base_executor_smoke
from services.fusion_api.app.smoke_artifact import run_fusion_artifact_smoke
from services.fusion_api.app.smoke_sse import run_fusion_sse_smoke
from services.fusion_api.app.smoke_ui import run_fusion_ui_smoke
from services.fusion_api.app.smoke_upload import DEFAULT_BASE_URL as DEFAULT_FUSION_URL
from services.fusion_api.app.smoke_upload import DEFAULT_WORKSPACE_ROOT, run_upload_smoke


@dataclass(frozen=True, slots=True)
class ShadowStackSmokeResult:
    fusion_upload_ok: bool
    executor_ok: bool
    executor_stream_ok: bool | None = None
    r_base_executor_ok: bool | None = None
    fusion_sse_ok: bool | None = None
    fusion_artifact_ok: bool | None = None
    fusion_ui_ok: bool | None = None


UploadSmoke = Callable[..., Any]
ExecutorSmoke = Callable[..., Any]
ExecutorStreamSmoke = Callable[..., Any]
RBaseSmoke = Callable[..., Any]
SseSmoke = Callable[..., Any]
ArtifactSmoke = Callable[..., Any]
UiSmoke = Callable[..., Any]


def run_shadow_stack_smoke(
    *,
    fusion_url: str = DEFAULT_FUSION_URL,
    executor_url: str = DEFAULT_EXECUTOR_URL,
    r_base_url: str = "http://127.0.0.1:8011",
    workspace_root: Path = DEFAULT_WORKSPACE_ROOT,
    include_r_base: bool = False,
    include_executor_stream: bool = False,
    include_sse: bool = False,
    include_artifact: bool = False,
    include_ui: bool = False,
    include_ui_artifact: bool = False,
    full_product: bool = False,
    ui_route_path: str = "/legacy",
    allow_sse_error: bool = False,
    upload_smoke: UploadSmoke = run_upload_smoke,
    executor_smoke: ExecutorSmoke = run_executor_smoke,
    executor_stream_smoke: ExecutorStreamSmoke = run_executor_stream_smoke,
    r_base_smoke: RBaseSmoke = run_r_base_executor_smoke,
    sse_smoke: SseSmoke = run_fusion_sse_smoke,
    artifact_smoke: ArtifactSmoke = run_fusion_artifact_smoke,
    ui_smoke: UiSmoke = run_fusion_ui_smoke,
) -> ShadowStackSmokeResult:
    if full_product:
        include_r_base = True
        include_executor_stream = True
        include_sse = True
        include_artifact = True
        include_ui = True
        include_ui_artifact = True
        ui_route_path = "/app"

    upload_smoke(base_url=fusion_url, workspace_root=workspace_root)
    executor_smoke(
        base_url=executor_url,
        workspace_root=workspace_root,
        workspace_path=f"executor-smoke-{int(time.time())}",
    )
    executor_stream_ok = None
    if include_executor_stream:
        executor_stream_smoke(
            base_url=executor_url,
            workspace_root=workspace_root,
            workspace_path=f"executor-stream-smoke-{int(time.time())}",
        )
        executor_stream_ok = True
    r_base_executor_ok = None
    if include_r_base:
        r_base_smoke(
            base_url=r_base_url,
            workspace_root=workspace_root,
            workspace_path=f"executor-r-base-smoke-{int(time.time())}",
        )
        r_base_executor_ok = True
    fusion_sse_ok = None
    if include_sse:
        attempts = 2 if full_product and not allow_sse_error else 1
        last_error: Exception | None = None
        for _attempt in range(attempts):
            try:
                sse_smoke(base_url=fusion_url, allow_error=allow_sse_error, orchestrator=full_product)
                fusion_sse_ok = True
                break
            except Exception as exc:
                last_error = exc
        if fusion_sse_ok is not True and last_error is not None:
            raise last_error
    fusion_artifact_ok = None
    if include_artifact:
        attempts = 2 if full_product else 1
        last_error = None
        for _attempt in range(attempts):
            try:
                artifact_smoke(
                    base_url=fusion_url,
                    workspace_root=workspace_root,
                    seed_artifact=True,
                    orchestrator=full_product,
                )
                fusion_artifact_ok = True
                break
            except Exception as exc:
                last_error = exc
        if fusion_artifact_ok is not True and last_error is not None:
            raise last_error
    fusion_ui_ok = None
    if include_ui:
        ui_smoke(
            base_url=fusion_url,
            route_path=ui_route_path,
            workspace_root=workspace_root,
            include_artifact=include_ui_artifact,
        )
        fusion_ui_ok = True
    return ShadowStackSmokeResult(
        fusion_upload_ok=True,
        executor_ok=True,
        executor_stream_ok=executor_stream_ok,
        r_base_executor_ok=r_base_executor_ok,
        fusion_sse_ok=fusion_sse_ok,
        fusion_artifact_ok=fusion_artifact_ok,
        fusion_ui_ok=fusion_ui_ok,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run live Biomni Fusion shadow stack smoke checks.")
    parser.add_argument("--fusion-url", default=DEFAULT_FUSION_URL)
    parser.add_argument("--executor-url", default=DEFAULT_EXECUTOR_URL)
    parser.add_argument("--r-base-url", default="http://127.0.0.1:8011")
    parser.add_argument("--workspace-root", type=Path, default=DEFAULT_WORKSPACE_ROOT)
    parser.add_argument("--include-r-base", action="store_true")
    parser.add_argument("--include-executor-stream", action="store_true")
    parser.add_argument("--include-sse", action="store_true")
    parser.add_argument("--include-artifact", action="store_true")
    parser.add_argument("--include-ui", action="store_true")
    parser.add_argument("--include-ui-artifact", action="store_true")
    parser.add_argument(
        "--full-product",
        action="store_true",
        help="Run upload, executor, executor stream, R, SSE, artifact, and React UI smoke checks.",
    )
    parser.add_argument("--ui-route-path", default="/legacy")
    parser.add_argument("--allow-sse-error", action="store_true")
    args = parser.parse_args()

    result = run_shadow_stack_smoke(
        fusion_url=args.fusion_url,
        executor_url=args.executor_url,
        r_base_url=args.r_base_url,
        workspace_root=args.workspace_root,
        include_r_base=args.include_r_base,
        include_executor_stream=args.include_executor_stream,
        include_sse=args.include_sse,
        include_artifact=args.include_artifact,
        include_ui=args.include_ui,
        include_ui_artifact=args.include_ui_artifact,
        full_product=args.full_product,
        ui_route_path=args.ui_route_path,
        allow_sse_error=args.allow_sse_error,
    )
    print(
        json.dumps(
            {
                "fusion_upload_ok": result.fusion_upload_ok,
                "executor_ok": result.executor_ok,
                "executor_stream_ok": result.executor_stream_ok,
                "r_base_executor_ok": result.r_base_executor_ok,
                "fusion_sse_ok": result.fusion_sse_ok,
                "fusion_artifact_ok": result.fusion_artifact_ok,
                "fusion_ui_ok": result.fusion_ui_ok,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
