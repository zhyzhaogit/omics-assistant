from pathlib import Path
from services.fusion_api.app.smoke_stack import ShadowStackSmokeResult, run_shadow_stack_smoke


def test_shadow_stack_smoke_runs_fusion_upload_and_executor_smokes(tmp_path):
    calls: list[tuple[str, str, object]] = []

    def fake_upload_smoke(*, base_url, workspace_root):
        calls.append(("fusion", base_url, workspace_root))
        return object()

    def fake_executor_smoke(*, base_url, workspace_root, workspace_path):
        calls.append(("executor", base_url, workspace_root))
        assert workspace_path.startswith("executor-smoke-")
        return object()

    result = run_shadow_stack_smoke(
        fusion_url="http://fusion.test",
        executor_url="http://executor.test",
        workspace_root=tmp_path,
        upload_smoke=fake_upload_smoke,
        executor_smoke=fake_executor_smoke,
    )

    assert result == ShadowStackSmokeResult(fusion_upload_ok=True, executor_ok=True)
    assert calls == [
        ("fusion", "http://fusion.test", tmp_path),
        ("executor", "http://executor.test", tmp_path),
    ]


def test_shadow_stack_smoke_optionally_runs_fusion_sse_smoke(tmp_path):
    calls: list[str] = []

    def fake_upload_smoke(**kwargs):
        calls.append("upload")
        return object()

    def fake_executor_smoke(**kwargs):
        calls.append("executor")
        return object()

    def fake_sse_smoke(**kwargs):
        calls.append(f"sse:{kwargs['base_url']}:{kwargs['allow_error']}")
        return object()

    result = run_shadow_stack_smoke(
        fusion_url="http://fusion.test",
        executor_url="http://executor.test",
        workspace_root=tmp_path,
        include_sse=True,
        allow_sse_error=True,
        upload_smoke=fake_upload_smoke,
        executor_smoke=fake_executor_smoke,
        sse_smoke=fake_sse_smoke,
    )

    assert result == ShadowStackSmokeResult(fusion_upload_ok=True, executor_ok=True, fusion_sse_ok=True)
    assert calls == ["upload", "executor", "sse:http://fusion.test:True"]


def test_shadow_stack_smoke_optionally_runs_fusion_artifact_smoke(tmp_path):
    calls: list[str] = []

    def fake_upload_smoke(**kwargs):
        calls.append("upload")
        return object()

    def fake_executor_smoke(**kwargs):
        calls.append("executor")
        return object()

    def fake_artifact_smoke(**kwargs):
        assert kwargs["seed_artifact"] is True
        assert kwargs["workspace_root"] == tmp_path
        calls.append(f"artifact:{kwargs['base_url']}")
        return object()

    result = run_shadow_stack_smoke(
        fusion_url="http://fusion.test",
        executor_url="http://executor.test",
        workspace_root=tmp_path,
        include_artifact=True,
        upload_smoke=fake_upload_smoke,
        executor_smoke=fake_executor_smoke,
        artifact_smoke=fake_artifact_smoke,
    )

    assert result == ShadowStackSmokeResult(
        fusion_upload_ok=True,
        executor_ok=True,
        fusion_sse_ok=None,
        fusion_artifact_ok=True,
    )
    assert calls == ["upload", "executor", "artifact:http://fusion.test"]


def test_shadow_stack_smoke_optionally_runs_fusion_ui_smoke(tmp_path):
    calls: list[str] = []

    def fake_upload_smoke(**kwargs):
        calls.append("upload")
        return object()

    def fake_executor_smoke(**kwargs):
        calls.append("executor")
        return object()

    def fake_ui_smoke(**kwargs):
        assert kwargs["workspace_root"] == tmp_path
        assert kwargs["include_artifact"] is True
        assert kwargs["route_path"] == "/app"
        calls.append(f"ui:{kwargs['base_url']}:{kwargs['route_path']}")
        return object()

    result = run_shadow_stack_smoke(
        fusion_url="http://fusion.test",
        executor_url="http://executor.test",
        workspace_root=tmp_path,
        include_ui=True,
        include_ui_artifact=True,
        ui_route_path="/app",
        upload_smoke=fake_upload_smoke,
        executor_smoke=fake_executor_smoke,
        ui_smoke=fake_ui_smoke,
    )

    assert result.fusion_ui_ok is True
    assert calls == ["upload", "executor", "ui:http://fusion.test:/app"]


def test_shadow_stack_smoke_optionally_runs_r_base_executor_smoke(tmp_path):
    calls: list[str] = []

    def fake_upload_smoke(**kwargs):
        calls.append("upload")
        return object()

    def fake_executor_smoke(**kwargs):
        calls.append(f"executor:{kwargs['base_url']}")
        return object()

    def fake_r_base_smoke(**kwargs):
        assert kwargs["base_url"] == "http://r-base.test"
        assert kwargs["workspace_root"] == tmp_path
        assert kwargs["workspace_path"].startswith("executor-r-base-smoke-")
        calls.append("r-base")
        return object()

    result = run_shadow_stack_smoke(
        fusion_url="http://fusion.test",
        executor_url="http://executor.test",
        r_base_url="http://r-base.test",
        workspace_root=tmp_path,
        include_r_base=True,
        upload_smoke=fake_upload_smoke,
        executor_smoke=fake_executor_smoke,
        r_base_smoke=fake_r_base_smoke,
    )

    assert result.r_base_executor_ok is True
    assert calls == ["upload", "executor:http://executor.test", "r-base"]


def test_shadow_stack_smoke_full_product_preset_runs_all_product_smokes(tmp_path):
    calls: list[str] = []

    def fake_upload_smoke(**kwargs):
        calls.append('upload')
        return object()

    def fake_executor_smoke(**kwargs):
        calls.append('executor')
        return object()

    def fake_executor_stream_smoke(**kwargs):
        calls.append('executor-stream')
        return object()

    def fake_r_base_smoke(**kwargs):
        calls.append('r-base')
        return object()

    def fake_sse_smoke(**kwargs):
        assert kwargs['allow_error'] is False
        assert kwargs['orchestrator'] is True
        calls.append('sse')
        return object()

    def fake_artifact_smoke(**kwargs):
        assert kwargs['seed_artifact'] is True
        assert kwargs['orchestrator'] is True
        calls.append('artifact')
        return object()

    def fake_ui_smoke(**kwargs):
        assert kwargs['include_artifact'] is True
        assert kwargs['route_path'] == '/app'
        calls.append('ui')
        return object()

    result = run_shadow_stack_smoke(
        fusion_url='http://fusion.test',
        executor_url='http://executor.test',
        r_base_url='http://r-base.test',
        workspace_root=tmp_path,
        full_product=True,
        upload_smoke=fake_upload_smoke,
        executor_smoke=fake_executor_smoke,
        executor_stream_smoke=fake_executor_stream_smoke,
        r_base_smoke=fake_r_base_smoke,
        sse_smoke=fake_sse_smoke,
        artifact_smoke=fake_artifact_smoke,
        ui_smoke=fake_ui_smoke,
    )

    assert result == ShadowStackSmokeResult(
        fusion_upload_ok=True,
        executor_ok=True,
        executor_stream_ok=True,
        r_base_executor_ok=True,
        fusion_sse_ok=True,
        fusion_artifact_ok=True,
        fusion_ui_ok=True,
    )
    assert calls == ['upload', 'executor', 'executor-stream', 'r-base', 'sse', 'artifact', 'ui']


def test_shadow_stack_smoke_cli_exposes_full_product_preset():
    source = Path('services/fusion_api/app/smoke_stack.py').read_text(encoding='utf-8')

    assert '--full-product' in source
    assert '--include-executor-stream' in source
    assert 'full_product=args.full_product' in source
    assert 'include_executor_stream=args.include_executor_stream' in source


def test_shadow_runbook_documents_full_product_smoke_and_safe_docker_cleanup():
    runbook = Path('docs/fusion-shadow-runbook.md').read_text(encoding='utf-8')

    assert '--full-product' in runbook
    assert 'executor streaming path' in runbook
    assert '"executor_stream_ok": true' in runbook
    assert 'smoke_stack' in runbook
    assert 'docker builder prune -af' in runbook
    assert 'Do not prune volumes' in runbook
    assert 'Do not remove running biomni' in runbook


def test_shadow_stack_full_product_retries_sse_once_before_failing(tmp_path):
    calls: list[str] = []

    def fake_upload_smoke(**kwargs):
        calls.append('upload')
        return object()

    def fake_executor_smoke(**kwargs):
        calls.append('executor')
        return object()

    def fake_executor_stream_smoke(**kwargs):
        calls.append('executor-stream')
        return object()

    def fake_r_base_smoke(**kwargs):
        calls.append('r-base')
        return object()

    def fake_sse_smoke(**kwargs):
        calls.append('sse')
        if calls.count('sse') == 1:
            raise RuntimeError('transient runtime error')
        return object()

    def fake_artifact_smoke(**kwargs):
        calls.append('artifact')
        return object()

    def fake_ui_smoke(**kwargs):
        calls.append('ui')
        return object()

    result = run_shadow_stack_smoke(
        fusion_url='http://fusion.test',
        executor_url='http://executor.test',
        r_base_url='http://r-base.test',
        workspace_root=tmp_path,
        full_product=True,
        upload_smoke=fake_upload_smoke,
        executor_smoke=fake_executor_smoke,
        executor_stream_smoke=fake_executor_stream_smoke,
        r_base_smoke=fake_r_base_smoke,
        sse_smoke=fake_sse_smoke,
        artifact_smoke=fake_artifact_smoke,
        ui_smoke=fake_ui_smoke,
    )

    assert result.fusion_sse_ok is True
    assert calls == ['upload', 'executor', 'executor-stream', 'r-base', 'sse', 'sse', 'artifact', 'ui']


def test_shadow_stack_full_product_retries_artifact_once_before_failing(tmp_path):
    calls: list[str] = []

    def fake_upload_smoke(**kwargs):
        calls.append('upload')
        return object()

    def fake_executor_smoke(**kwargs):
        calls.append('executor')
        return object()

    def fake_executor_stream_smoke(**kwargs):
        calls.append('executor-stream')
        return object()

    def fake_r_base_smoke(**kwargs):
        calls.append('r-base')
        return object()

    def fake_sse_smoke(**kwargs):
        calls.append('sse')
        return object()

    def fake_artifact_smoke(**kwargs):
        calls.append('artifact')
        if calls.count('artifact') == 1:
            raise RuntimeError('transient artifact stream miss')
        return object()

    def fake_ui_smoke(**kwargs):
        calls.append('ui')
        return object()

    result = run_shadow_stack_smoke(
        fusion_url='http://fusion.test',
        executor_url='http://executor.test',
        r_base_url='http://r-base.test',
        workspace_root=tmp_path,
        full_product=True,
        upload_smoke=fake_upload_smoke,
        executor_smoke=fake_executor_smoke,
        executor_stream_smoke=fake_executor_stream_smoke,
        r_base_smoke=fake_r_base_smoke,
        sse_smoke=fake_sse_smoke,
        artifact_smoke=fake_artifact_smoke,
        ui_smoke=fake_ui_smoke,
    )

    assert result.fusion_artifact_ok is True
    assert calls == ['upload', 'executor', 'executor-stream', 'r-base', 'sse', 'artifact', 'artifact', 'ui']
