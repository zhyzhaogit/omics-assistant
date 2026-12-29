"""Synthetic executor receipts for in-process Fusion runtime clients."""

from omics_assistant.agent.events import AgentEvent


def execution_completed(session_id: str, run_id: str, action_id: str, *, exit_code: int = 0, **metadata) -> AgentEvent:
    return AgentEvent(
        type="execution_completed",
        session_id=session_id,
        run_id=run_id,
        metadata={
            **metadata,
            "run_id": run_id,
            "action_id": action_id,
            "ok": exit_code == 0,
            "exit_code": exit_code,
            "timed_out": False,
            "cancelled": False,
        },
    )
