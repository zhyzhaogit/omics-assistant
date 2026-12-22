import re
from unittest.mock import MagicMock, patch

import pytest
from biomni.agent.a1 import A1
from langchain_core.messages import AIMessage, HumanMessage


def _make_minimal_agent() -> A1:
    agent = A1.__new__(A1)
    agent.module2api = {}
    agent.data_lake_dict = {}
    agent.library_content_dict = {}
    agent.path = "/tmp"
    agent.timeout_seconds = 600
    agent._custom_tools = {}
    agent._custom_data = {}
    agent._custom_software = {}
    agent.know_how_loader = MagicMock(documents={})
    agent.llm = MagicMock()
    return agent


def _extract_generate_function(agent: A1):
    captured = {}

    class FakeGraph:
        def __init__(self, *args, **kwargs):
            pass

        def add_node(self, name, fn):
            captured[name] = fn

        def add_edge(self, *args, **kwargs):
            pass

        def add_conditional_edges(self, *args, **kwargs):
            pass

        def compile(self, *args, **kwargs):
            return self

    agent.system_prompt = "system prompt"
    with patch("biomni.agent.a1.StateGraph", FakeGraph):
        agent.configure()
    return captured["generate"]


def _extract_execute_function(agent: A1):
    from unittest.mock import patch as _patch

    captured = {}

    class FakeGraph:
        def __init__(self, *args, **kwargs):
            pass

        def add_node(self, name, fn):
            captured[name] = fn

        def add_edge(self, *args, **kwargs):
            pass

        def add_conditional_edges(self, *args, **kwargs):
            pass

        def compile(self, *args, **kwargs):
            return self

    agent.system_prompt = "system prompt"
    with _patch("biomni.agent.a1.StateGraph", FakeGraph):
        agent.configure()
    return captured["execute"]


def _extract_configured_node(agent: A1, node_name: str):
    captured = {}

    class FakeGraph:
        def __init__(self, *args, **kwargs):
            pass

        def add_node(self, name, fn):
            captured[name] = fn

        def add_edge(self, *args, **kwargs):
            pass

        def add_conditional_edges(self, *args, **kwargs):
            pass

        def compile(self, *args, **kwargs):
            return self

    agent.system_prompt = "system prompt"
    with patch("biomni.agent.a1.StateGraph", FakeGraph):
        agent.configure()
    return captured[node_name]


def test_generate_records_provider_reasoning_content_for_retry_when_no_xml_tags():
    agent = _make_minimal_agent()
    generate = _extract_generate_function(agent)
    agent.llm.invoke.return_value = AIMessage(
        content="思考与推理：hidden provider reasoning without tags",
        additional_kwargs={"reasoning_content": "hidden provider reasoning without tags"},
    )

    state = {"messages": []}

    new_state = generate(state)

    assert new_state["next_step"] == "generate"
    assert len(new_state["messages"]) == 2
    assert "思考与推理" in new_state["messages"][0].content
    assert "Each response must include" in new_state["messages"][1].content


def test_generate_keeps_regenerating_after_repeated_missing_action_tags():
    agent = _make_minimal_agent()
    generate = _extract_generate_function(agent)
    agent.llm.invoke.side_effect = [
        AIMessage(content="plain answer without required tags"),
        AIMessage(content="still missing tags"),
        AIMessage(content="missing tags again"),
    ]

    state = {"messages": []}
    state = generate(state)
    assert state["next_step"] == "generate"
    assert "Each response must include" in state["messages"][-1].content

    state = generate(state)

    # Repeated format slips stay non-fatal: the run regenerates with feedback
    # and only the generate-call cap ends it.
    assert state["next_step"] == "generate"
    assert "Execution terminated" not in state["messages"][-1].content


def test_generate_blocks_solution_before_any_execution_when_required():
    agent = _make_minimal_agent()
    generate = _extract_generate_function(agent)
    agent.require_execution = True
    agent._execution_rounds = 0
    agent._execution_mandates = 0
    agent.llm.invoke.return_value = AIMessage(
        content="Analysis complete. <solution>DESeq2 found 6 significant genes.</solution>"
    )

    state = {"messages": []}
    state = generate(state)

    assert state["next_step"] == "generate"
    assert "no code has been executed" in state["messages"][-1].content

    # After the mandate budget is spent the model's answer goes through.
    state = {"messages": []}
    agent._execution_mandates = 2
    state = generate(state)
    assert state["next_step"] == "end"


def test_generate_serves_execution_mandate_on_tagless_fabrication():
    agent = _make_minimal_agent()
    generate = _extract_generate_function(agent)
    agent.require_execution = True
    agent._execution_rounds = 0
    agent._execution_mandates = 0
    agent.llm.invoke.side_effect = [
        AIMessage(content="Computed the group-wise mean and saved group_stats.csv."),
        AIMessage(content="The aggregated file was saved as region_totals.csv with totals."),
    ]

    state = {"messages": []}
    state = generate(state)

    # Tagless answers narrating results must receive the execution mandate,
    # not the generic format-retry feedback.
    assert state["next_step"] == "generate"
    assert "no code has been executed" in state["messages"][-1].content

    state = generate(state)
    assert state["next_step"] == "generate"
    assert "no code has been executed" in state["messages"][-1].content


def test_forced_end_reports_error_when_execution_never_happened():
    agent = _make_minimal_agent()
    agent.max_generate_calls = 10
    generate = _extract_generate_function(agent)
    agent.require_execution = True
    agent._execution_rounds = 0
    agent._execution_mandates = 2
    agent.llm.invoke.return_value = AIMessage(content="Still no tags, results are ready though.")

    state = {"messages": []}
    for _ in range(11):  # MAX_GENERATE_CALLS is 10; the next call terminates.
        state = generate(state)

    from biomni.agent.a1 import A1_EXECUTION_NEVER_HAPPENED_MESSAGE

    assert state["next_step"] == "end"
    assert state["messages"][-1].content == A1_EXECUTION_NEVER_HAPPENED_MESSAGE
    assert "<solution>" not in state["messages"][-1].content


def test_generate_accepts_solution_after_execution_when_required():
    agent = _make_minimal_agent()
    generate = _extract_generate_function(agent)
    agent.require_execution = True
    agent._execution_rounds = 1
    agent._execution_mandates = 0
    agent.llm.invoke.return_value = AIMessage(content="<solution>Results from the executed analysis.</solution>")

    state = {"messages": []}
    state = generate(state)
    assert state["next_step"] == "end"


def test_generate_extracts_numeric_solution_from_malformed_tag_feedback_response():
    agent = _make_minimal_agent()
    generate = _extract_generate_function(agent)
    agent.llm.invoke.return_value = AIMessage(
        content="标签”的格式；同时原任务要求最终只给出数字答案。因此在\n计划：\n[✓] 使用 <solution> 标签输出（已完成）\n<solution>4</solution>"
    )

    state = {"messages": []}

    new_state = generate(state)

    assert new_state["next_step"] == "end"
    assert re.search(r"<solution>\s*4\s*</solution>", new_state["messages"][-1].content)


def test_generate_normalizes_markdown_code_block_to_execute_tag():
    agent = _make_minimal_agent()
    generate = _extract_generate_function(agent)
    agent.llm.invoke.return_value = AIMessage(content="```python\nprint(2 + 4)\n```")

    state = {"messages": []}

    new_state = generate(state)

    assert new_state["next_step"] == "execute"
    assert "<execute>" in new_state["messages"][-1].content
    assert "print(2 + 4)" in new_state["messages"][-1].content


def test_generate_discards_actions_after_the_first_execute_block():
    agent = _make_minimal_agent()
    generate = _extract_generate_function(agent)
    plan = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create",'
        '"steps":[{"title":"Inspect input","status":"pending"}]}}</tool_call>'
    )
    agent.llm.invoke.return_value = AIMessage(
        content=(
            f"{plan}\n<execute>print('first')</execute>\n"
            '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
            '"step_num":1,"status":"completed"}}</tool_call>\n'
            "<execute>print('phantom')</execute>\n"
            "<solution>Phantom outputs were created.</solution>"
        )
    )

    new_state = generate({"messages": []})

    assert new_state["next_step"] == "execute"
    assert new_state["messages"][-1].content == f"{plan}\n<execute>print('first')</execute>"


def test_generate_reminds_next_turn_of_actual_normalized_plan_without_synthetic_completion():
    agent = _make_minimal_agent()
    generate = _extract_generate_function(agent)
    agent._todo_plan_state = []
    create = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":['
        '{"title":"Inspect inputs","status":"in_progress"},'
        '{"title":"Run analysis","status":"pending"}]}}</tool_call>'
    )
    premature = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"step_num":1,"status":"completed"}}</tool_call>'
    )
    explicit_completion = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"step_num":1,"status":"completed"}}</tool_call>'
    )
    agent.llm.invoke.side_effect = [
        AIMessage(content=f"{create}<execute>print('inspected')</execute>{premature}"),
        AIMessage(content=f"{explicit_completion}<solution>Observed value: 1.23</solution>"),
    ]

    state = generate({"messages": []})
    state["messages"].append(AIMessage(content="<observation>inspected value: 1.234</observation>"))
    state = generate(state)

    first_messages = agent.llm.invoke.call_args_list[0].args[0]
    second_messages = agent.llm.invoke.call_args_list[1].args[0]
    first_system_prompt = first_messages[0].content
    second_system_prompt = second_messages[0].content
    first_trailing = first_messages[-1]
    second_trailing = second_messages[-1]
    assert first_system_prompt == second_system_prompt
    assert "CURRENT NORMALIZED TODO STATE" not in first_system_prompt
    assert "CURRENT NORMALIZED TODO STATE" not in second_system_prompt
    assert isinstance(first_trailing, HumanMessage)
    assert isinstance(second_trailing, HumanMessage)
    assert "round consistently" in first_trailing.content
    assert "CURRENT NORMALIZED TODO STATE" not in first_trailing.content
    assert "step 1: in_progress - Inspect inputs" in second_trailing.content
    assert "step 2: pending - Run analysis" in second_trailing.content
    assert "real <observation>" in second_trailing.content
    assert "result files" in second_trailing.content
    assert "round consistently" in second_trailing.content
    assert agent.llm.invoke.call_count == 2
    assert [step["status"] for step in agent._todo_plan_state] == ["completed", "pending"]
    assert state["next_step"] == "end"


def test_execute_accepts_uppercase_execute_tags_and_uses_bash_runner():
    agent = _make_minimal_agent()
    execute = _extract_configured_node(agent, "execute")

    with patch("biomni.agent.a1.run_with_timeout", return_value="ok") as run_with_timeout:
        new_state = execute({"messages": [AIMessage(content="<EXECUTE>#!BASH\necho ok</EXECUTE>")]})

    assert new_state["messages"][-1].content == "<observation>ok</observation>"
    runner, args = run_with_timeout.call_args.args[:2]
    assert runner.__name__ == "run_bash_script"
    assert args == ["echo ok"]


def test_format_retry_message_does_not_render_as_reasoning_in_gradio():
    pytest.importorskip("gradio", reason="Optional Gradio UI dependency is not installed")
    agent = _make_minimal_agent()
    agent.use_tool_retriever = False
    agent.main_history_copy = []
    retry_message = "Each response must include thinking process followed by either"

    class FakeApp:
        def stream(self, inputs, stream_mode, config):
            yield {"messages": inputs["messages"] + [HumanMessage(content=retry_message)], "next_step": "generate"}
            yield {
                "messages": inputs["messages"]
                + [
                    AIMessage(
                        content="思考与推理：需要按系统格式要求使用 <solution> 标签，同时给出计算结果。\n<solution>4</solution>"
                    )
                ],
                "next_step": "end",
            }

    agent.app = FakeApp()

    with patch.dict("os.environ", {"BIOMNI_EXPOSE_DEBUG_GENERATE_RESPONSE": "1"}):
        generate_response = agent.launch_gradio_demo(require_verification=False)
    outputs = list(
        generate_response(
            {"text": "Use Python to calculate 2 + 2, then give only the final numeric answer.", "files": []},
            [],
            [],
        )
    )

    all_inner_messages = [msg for inner_history, _main_history in outputs for msg in inner_history]
    assert all(retry_message not in getattr(msg, "content", "") for msg in all_inner_messages)
    _inner_history, final_main_history = outputs[-1]
    assert final_main_history[-1].content == "4"


def test_gradio_hides_transient_tool_retrieval_placeholder_after_completion():
    pytest.importorskip("gradio", reason="Optional Gradio UI dependency is not installed")
    agent = _make_minimal_agent()
    agent.use_tool_retriever = True
    agent.main_history_copy = []
    agent._prepare_resources_for_retrieval = MagicMock(return_value={})
    agent.update_system_prompt_with_selected_resources = MagicMock()

    class FakeApp:
        def stream(self, inputs, stream_mode, config):
            yield {
                "messages": inputs["messages"]
                + [AIMessage(content="Reasoning before final answer.\n<solution>Done</solution>")],
                "next_step": "end",
            }

    agent.app = FakeApp()

    with patch.dict("os.environ", {"BIOMNI_EXPOSE_DEBUG_GENERATE_RESPONSE": "1"}):
        generate_response = agent.launch_gradio_demo(require_verification=False)
    outputs = list(generate_response({"text": "simple question", "files": []}, [], []))

    final_inner_history, final_main_history = outputs[-1]
    assert final_main_history[-1].content == "Done"
    assert all(
        getattr(msg, "content", "") != "Retrieving relevant tools, data lake items, and libraries..."
        for msg in final_inner_history
    )
    agent._prepare_resources_for_retrieval.assert_called_once_with("simple question")


def test_save_conversation_history_does_not_generate_markdown_when_pdf_disabled(capsys):
    agent = _make_minimal_agent()
    agent.log = []
    agent._generate_markdown_content = MagicMock(side_effect=AssertionError("should not generate markdown"))

    agent.save_conversation_history("unused", save_pdf=False)

    assert "PDF saving is disabled" in capsys.readouterr().out
    agent._generate_markdown_content.assert_not_called()


def test_a1_execute_graph_step_method_runs_bash_execution_block_directly():
    agent = _make_minimal_agent()

    with patch("biomni.agent.a1.run_with_timeout", return_value="ok") as run_with_timeout:
        new_state = agent._execute_graph_step({"messages": [AIMessage(content="<execute>#!BASH\necho ok</execute>")]})

    assert new_state["messages"][-1].content == "<observation>ok</observation>"
    runner, args = run_with_timeout.call_args.args[:2]
    assert runner.__name__ == "run_bash_script"
    assert args == ["echo ok"]


def test_a1_self_critic_graph_step_method_adds_feedback_until_round_limit():
    agent = _make_minimal_agent()
    agent.user_task = "answer"
    agent.critic_count = 0
    agent.llm.invoke.return_value = AIMessage(content="need more evidence")

    state = agent._execute_self_critic_graph_step({"messages": [AIMessage(content="draft")]}, test_time_scale_round=1)

    assert state["next_step"] == "generate"
    assert agent.critic_count == 1
    assert "need more evidence" in state["messages"][-1].content

    state = agent._execute_self_critic_graph_step(state, test_time_scale_round=1)

    assert state["next_step"] == "end"


@pytest.mark.parametrize(
    "error",
    [
        "Traceback (most recent call last):\nValueError: incompatible array dimensions",
        "ValueError: design matrix is singular",
    ],
)
def test_error_recovery_advice_is_modality_neutral(error):
    agent = _make_minimal_agent()
    with patch("biomni.agent.a1.run_with_timeout", return_value=error):
        state = agent._execute_graph_step({"messages": [AIMessage(content="<execute>print(1)</execute>")]})
    observation = state["messages"][-1].content
    assert error in observation
    assert "count_df.T" not in observation
    assert "sample metadata" not in observation
    assert "library size QC" not in observation
    assert "<execute>" in observation or "DO NOT retry" in observation
