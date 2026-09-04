"""Live-stack smoke: the same flow `scripts/smoke_dev_stack.py` drives.

Deselected by default (`pytest -m "not live"`); run explicitly with
`pytest -m live` while the biomni-next development stack is up.
"""

from __future__ import annotations

import pytest

import scripts.smoke_dev_stack as smoke

pytestmark = pytest.mark.live


def test_dev_stack_full_user_flow_smoke():
    try:
        steps = smoke.run_smoke(smoke.DEFAULT_BASE_URL)
    except smoke.StackUnavailable as exc:
        pytest.skip(f"dev stack not running at {smoke.DEFAULT_BASE_URL}: {exc}")
    failures = [step for step in steps if step.status == "FAIL"]
    detail = "; ".join(f"{step.name}: {step.detail}" for step in failures)
    assert not failures, f"{len(failures)} smoke step(s) failed: {detail}"
