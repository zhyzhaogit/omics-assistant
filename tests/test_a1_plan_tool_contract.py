from biomni.agent.a1 import A1


def _make_minimal_agent() -> A1:
    agent = A1.__new__(A1)
    agent.data_lake_dict = {}
    agent.library_content_dict = {}
    agent.path = "/tmp/biomni"
    return agent


def test_a1_system_prompt_advertises_structured_plan_tool_contract():
    agent = _make_minimal_agent()

    prompt = agent._generate_system_prompt(
        tool_desc={},
        data_lake_content=[],
        library_content_list=[],
    )

    assert "TodoWrite" in prompt
    assert "EnterPlanMode" in prompt
    assert "ExitPlanMode" in prompt
    assert "<tool_call>" in prompt
    assert "<execute>" in prompt
    assert "<solution>" in prompt
    assert "plan-control events" in prompt


def test_a1_system_prompt_requires_todowrite_for_explicit_ui_checklists():
    agent = _make_minimal_agent()

    prompt = agent._generate_system_prompt(
        tool_desc={},
        data_lake_content=[],
        library_content_list=[],
    )

    assert "explicitly asks for a checklist" in prompt
    assert "must emit TodoWrite" in prompt
    assert "prose-only checklist" in prompt


def test_a1_system_prompt_guides_flexible_workspace_result_organization():
    agent = _make_minimal_agent()

    prompt = agent._generate_system_prompt(
        tool_desc={},
        data_lake_content=[],
        library_content_list=[],
    )

    assert "results/<task-slug>/" in prompt
    assert "workspace-relative" in prompt
    assert "do not create empty boilerplate" in prompt


def test_a1_system_prompt_keeps_verification_files_outside_deliverables():
    prompt = _make_minimal_agent()._generate_system_prompt(
        tool_desc={}, data_lake_content=[], library_content_list=[],
    )

    assert ".scratch/" in prompt
    assert "tempfile.TemporaryDirectory" in prompt
    assert "not published" in prompt

def test_plan_tool_parser_accepts_tagged_json_and_rejects_execute_code():
    from biomni.agent.plan_tools import extract_plan_tool_call, is_plan_tool_call

    text = '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":[{"title":"QC","status":"pending"}]}}</tool_call>'

    call = extract_plan_tool_call(text)

    assert call is not None
    assert call.name == "TodoWrite"
    assert call.arguments["mode"] == "create"
    assert is_plan_tool_call(text)
    assert not is_plan_tool_call('<execute>{"name":"TodoWrite"}</execute>')
    assert extract_plan_tool_call('<tool_call>{"name":"ExecuteCode","arguments":{}}</tool_call>') is None


def test_a1_generate_routes_plan_tool_call_to_end_without_executor_retry():
    from langchain_core.messages import AIMessage

    from tests.test_a1_generate_parsing import _extract_generate_function, _make_minimal_agent

    agent = _make_minimal_agent()
    generate = _extract_generate_function(agent)
    agent.llm.invoke.return_value = AIMessage(
        content='<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":[{"title":"QC","status":"pending"}]}}</tool_call>'
    )

    state = {"messages": []}

    new_state = generate(state)

    assert new_state["next_step"] == "end"
    assert len(new_state["messages"]) == 1
    assert "Each response must include" not in new_state["messages"][-1].content
