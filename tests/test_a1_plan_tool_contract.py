from biomni.agent.a1 import A1

_MALFORMED_REPEATED_OPENERS = (
    '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
    '"step_num":1,"status":"completed"},"result":"read inputs"}<tool_call>\n'
    '{"name":"TodoWrite","arguments":{"mode":"update_step",'
    '"step_num":2,"status":"completed"},"result":"calculated means"}<tool_call>\n'
    '{"name":"TodoWrite","arguments":{"mode":"update_step",'
    '"step_num":3,"status":"completed"},"result":"wrote outputs"}<tool_call>\n'
    '{"name":"TodoWrite","arguments":{"mode":"update_step",'
    '"step_num":4,"status":"completed"},"result":"verified outputs"}'
)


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
        tool_desc={},
        data_lake_content=[],
        library_content_list=[],
    )

    assert ".scratch/" in prompt
    assert "tempfile.TemporaryDirectory" in prompt
    assert "not published" in prompt


def test_a1_system_prompt_guides_bounded_public_cohort_api_requests():
    prompt = _make_minimal_agent()._generate_system_prompt(
        tool_desc={},
        data_lake_content=[],
        library_content_list=[],
    )

    assert "inspect paging and server-side filters" in prompt
    assert "request only target genes and samples" in prompt
    assert "do not fetch all mutations and then repeat the request once per sample" in prompt
    assert "bounded retries" in prompt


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


def test_plan_tool_parser_accepts_canonical_and_repeated_opener_sequences():
    from biomni.agent.plan_tools import extract_plan_tool_calls

    canonical = "".join(
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        f'"step_num":{step_num},"status":"completed"}}' + "}</tool_call>"
        for step_num in range(1, 5)
    )

    assert [call.arguments["step_num"] for call in extract_plan_tool_calls(canonical)] == [1, 2, 3, 4]
    assert [call.arguments["step_num"] for call in extract_plan_tool_calls(_MALFORMED_REPEATED_OPENERS)] == [1, 2, 3, 4]


def test_plan_tool_parser_keeps_exact_whole_string_json_support_without_scanning_prose():
    from biomni.agent.plan_tools import extract_plan_tool_calls, remove_plan_tool_calls

    raw = '{"name":"TodoWrite","arguments":{"mode":"update_step","step_num":2,"status":"completed"}}'
    unknown = '{"name":"UnknownTool","arguments":{"value":1}}'
    invalid = '{"name":"TodoWrite","arguments":'
    prose = f"prose before {raw}"

    assert [call.arguments["step_num"] for call in extract_plan_tool_calls(raw)] == [2]
    assert remove_plan_tool_calls(raw) == ""
    assert extract_plan_tool_calls(prose) == []
    assert remove_plan_tool_calls(unknown) == unknown
    assert remove_plan_tool_calls(invalid) == invalid
    assert remove_plan_tool_calls(prose) == prose


def test_plan_tool_parser_rejects_unknown_incomplete_and_action_body_payloads():
    from biomni.agent.plan_tools import extract_plan_tool_calls

    unknown = '<tool_call>{"name":"ExecuteCode","arguments":{"code":"print(1)"}}</tool_call>'
    incomplete = '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step"'
    execute_body = (
        "<execute>print(1)</execute>"
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"step_num":1,"status":"completed"}}</tool_call>'
    )
    solution_body = (
        "<solution>done</solution>"
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"step_num":1,"status":"completed"}}</tool_call>'
    )

    assert extract_plan_tool_calls(unknown) == []
    assert extract_plan_tool_calls(incomplete) == []
    assert extract_plan_tool_calls(execute_body) == []
    assert extract_plan_tool_calls(solution_body) == []


def test_plan_tool_parser_uses_decoded_json_end_not_markers_inside_fields():
    from biomni.agent.plan_tools import extract_plan_tool_calls, remove_plan_tool_calls

    text = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":['
        '{"title":"Explain <solution> and <tool_call> literally","status":"pending"}]}}</tool_call>'
        "<solution>final answer</solution>"
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"step_num":1,"status":"completed"}}</tool_call>'
    )

    calls = extract_plan_tool_calls(text)

    assert len(calls) == 1
    assert calls[0].arguments["steps"][0]["title"] == "Explain <solution> and <tool_call> literally"
    assert remove_plan_tool_calls(text) == (
        "<solution>final answer</solution>"
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"step_num":1,"status":"completed"}}</tool_call>'
    )


def test_plan_tool_removal_strips_only_decoded_known_malformed_spans():
    from biomni.agent.plan_tools import remove_plan_tool_calls

    unknown = '<tool_call>{"name":"UnknownTool","arguments":{"value":1}}</tool_call>'
    incomplete = '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step"'
    text = _MALFORMED_REPEATED_OPENERS + "<solution>done</solution>" + unknown + incomplete

    assert remove_plan_tool_calls(text) == "<solution>done</solution>" + unknown + incomplete


def test_plan_state_reducer_tracks_only_normalized_model_owned_updates():
    from biomni.agent.plan_tools import format_todo_plan_state_reminder, reduce_todo_plan_state
    from biomni.agent.response_parser import normalize_a1_model_response_content

    create = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":['
        '{"title":"Inspect inputs","status":"in_progress"},'
        '{"title":"Run analysis","status":"pending"}]}}</tool_call>'
    )
    premature = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"step_num":1,"status":"completed"}}</tool_call>'
    )
    normalized = normalize_a1_model_response_content(f"{create}<execute>print('inspect')</execute>{premature}")

    state = reduce_todo_plan_state([], normalized)

    assert [(step["title"], step["status"]) for step in state] == [
        ("Inspect inputs", "in_progress"),
        ("Run analysis", "pending"),
    ]
    assert "step 1: in_progress - Inspect inputs" in format_todo_plan_state_reminder(state)
    assert "real <observation>" in format_todo_plan_state_reminder(state)
    assert "round consistently" in format_todo_plan_state_reminder(state)
    assert "round consistently" in format_todo_plan_state_reminder([])
    assert "scientific notation" in format_todo_plan_state_reminder([])
    assert "do not round tiny nonzero values to zero" in format_todo_plan_state_reminder([])
    assert "unrounded source" in format_todo_plan_state_reminder([])
    assert "actual zero or numerical underflow" in format_todo_plan_state_reminder([])
    assert "CURRENT NORMALIZED TODO STATE" not in format_todo_plan_state_reminder([])

    supported = normalize_a1_model_response_content(f"{premature}<execute>print('run')</execute>")
    state = reduce_todo_plan_state(state, supported)

    assert [step["status"] for step in state] == ["completed", "pending"]


def test_plan_state_reducer_ignores_missing_or_out_of_range_updates():
    from biomni.agent.plan_tools import reduce_todo_plan_state

    create = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":['
        '{"title":"Only step","status":"in_progress"}]}}</tool_call>'
    )
    invalid_updates = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"step_num":2,"status":"completed"}}</tool_call>'
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"status":"completed"}}</tool_call>'
    )

    state = reduce_todo_plan_state([], create + invalid_updates)

    assert state == [{"title": "Only step", "status": "in_progress"}]


def test_plan_state_reducer_applies_all_recovered_repeated_opener_updates():
    from biomni.agent.plan_tools import reduce_todo_plan_state

    initial = [{"title": f"Step {step_num}", "status": "pending"} for step_num in range(1, 5)]

    state = reduce_todo_plan_state(initial, _MALFORMED_REPEATED_OPENERS + "<solution>done</solution>")

    assert [step["status"] for step in state] == ["completed"] * 4


def test_normalized_post_execute_plan_updates_do_not_create_phantom_progress():
    from biomni.agent.plan_tools import reduce_todo_plan_state
    from biomni.agent.response_parser import normalize_a1_model_response_content

    initial = [{"title": "Run analysis", "status": "pending"}]
    raw = (
        '<execute>print("run")</execute>'
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"step_num":1,"status":"completed"}}</tool_call>'
    )

    normalized = normalize_a1_model_response_content(raw)

    assert reduce_todo_plan_state(initial, normalized) == initial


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


def test_shared_a1_prompt_is_modality_neutral_and_keeps_inference_limits():
    prompt = _make_minimal_agent()._generate_system_prompt(
        tool_desc={},
        data_lake_content=[],
        library_content_list=[],
    )
    assert "PyDESeq2" not in prompt
    assert "understand_scRNA" not in prompt
    assert "library size QC" not in prompt
    assert "count_df.T" not in prompt
    assert "Gene | baseMean | log2FoldChange" not in prompt
    assert "causal" in prompt and "association" in prompt
    assert "confirmed design" in prompt
    assert "traceback" in prompt
    assert "reproducible" in prompt
    assert "TodoWrite" in prompt and ".scratch/" in prompt


def test_a1_system_prompt_distinguishes_current_computation_from_discussion():
    prompt = _make_minimal_agent()._generate_system_prompt(
        tool_desc={},
        data_lake_content=[],
        library_content_list=[],
    )
    assert "current request" in prompt
    assert "discussion, planning, clarification" in prompt
    assert "Do not repeat a previous analysis" in prompt
    assert "In your first turn, output your initial checklist" not in prompt
    assert "For a current computational task" in prompt
    assert "real <observe>" in prompt
    assert "traceback" in prompt.lower()
