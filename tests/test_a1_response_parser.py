from biomni.agent.response_parser import determine_a1_next_step, normalize_markdown_code_block_to_execute


def test_response_parser_routes_legacy_and_plan_control_tags():
    assert determine_a1_next_step("<execute>print(1)</execute>") == "execute"
    assert determine_a1_next_step("```python\nprint(1)\n```") == "execute"
    assert determine_a1_next_step("<solution>done</solution>") == "end"
    assert (
        determine_a1_next_step("<solution>Report with code:\n```python\nprint('hello')\n```\nDone.</solution>") == "end"
    )
    assert determine_a1_next_step("<execute>print(1)</execute><solution>done</solution>") == "execute"
    assert (
        determine_a1_next_step(
            '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":[{"title":"QC"}]}}</tool_call>'
        )
        == "end"
    )
    assert determine_a1_next_step("<think>need another step</think>") == "generate"
    assert determine_a1_next_step("plain prose without tags") is None


def test_markdown_code_block_normalization_preserves_runtime_language():
    assert normalize_markdown_code_block_to_execute("```r\nprint(pi)\n```") == "<execute>#!R\nprint(pi)</execute>"
    assert normalize_markdown_code_block_to_execute("```bash\necho ok\n```") == "<execute>#!BASH\necho ok</execute>"


def test_normalize_a1_model_response_content_concatenates_text_blocks_and_closes_tags():
    from biomni.agent.response_parser import normalize_a1_model_response_content

    normalized = normalize_a1_model_response_content(
        [
            {"type": "text", "text": "<execute>print(1)"},
            {"type": "tool_use", "name": "ignored"},
            {"type": "output_text", "content": ""},
        ]
    )

    assert normalized == "<execute>print(1)</execute>"


def test_normalize_a1_model_response_content_closes_solution_and_think_and_wraps_markdown():
    from biomni.agent.response_parser import normalize_a1_model_response_content

    assert normalize_a1_model_response_content("<solution>done") == "<solution>done</solution>"
    assert normalize_a1_model_response_content("<think>more") == "<think>more</think>"
    assert normalize_a1_model_response_content("```python\nprint(2)\n```") == "<execute>print(2)</execute>"


def test_normalize_a1_model_response_content_keeps_only_the_first_execute_action():
    from biomni.agent.response_parser import normalize_a1_model_response_content

    plan = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create",'
        '"steps":[{"title":"Inspect input","status":"pending"}]}}</tool_call>'
    )
    trailing_update = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
        '"step_num":1,"status":"completed"}}</tool_call>'
    )
    normalized = normalize_a1_model_response_content(
        f"{plan}\n<execute>print('first')</execute>\n"
        f"{trailing_update}\n<execute>print('phantom')</execute>\n"
        "This prose describes work that did not run."
        "<solution>Files were created.</solution>"
    )

    assert normalized == f"{plan}\n<execute>print('first')</execute>"


def test_missing_action_tag_recovery_always_prompts_to_regenerate():
    from biomni.agent.response_parser import choose_a1_missing_action_tag_recovery

    next_step, feedback = choose_a1_missing_action_tag_recovery()
    assert next_step == "generate"
    assert "Each response must include" in feedback

    # A prior format retry must not terminate the run: long tool loops lose
    # minutes of productive work to a single slipped tag. The generate-node
    # call cap remains the termination guard.
    next_step, feedback = choose_a1_missing_action_tag_recovery()
    assert next_step == "generate"
    assert "Each response must include" in feedback


def test_missing_action_tag_recovery_counts_legacy_no_tag_messages():
    from biomni.agent.response_parser import count_a1_format_retry_messages
    from langchain_core.messages import AIMessage

    assert count_a1_format_retry_messages([AIMessage(content="There are no tags in this response")]) == 1


def test_a1_route_helpers_validate_next_step_state():
    import pytest
    from biomni.agent.response_parser import route_a1_next_step, route_a1_self_critic_next_step

    assert route_a1_next_step({"next_step": "execute"}) == "execute"
    assert route_a1_next_step({"next_step": "generate"}) == "generate"
    assert route_a1_next_step({"next_step": "end"}) == "end"
    assert route_a1_self_critic_next_step({"next_step": "generate"}) == "generate"
    assert route_a1_self_critic_next_step({"next_step": "end"}) == "end"
    with pytest.raises(ValueError, match="Unexpected next_step"):
        route_a1_next_step({"next_step": "bad"})
    with pytest.raises(ValueError, match="Unexpected next_step"):
        route_a1_self_critic_next_step({"next_step": "execute"})


def test_stream_chunk_text_normalizes_tuple_tokens_and_content_blocks():
    from types import SimpleNamespace

    from biomni.agent.response_parser import extract_a1_stream_chunk_text

    assert extract_a1_stream_chunk_text((SimpleNamespace(content="hi"), {"meta": 1})) == "hi"
    assert (
        extract_a1_stream_chunk_text(SimpleNamespace(content=[{"text": "a"}, {"content": "b"}, {"name": "skip"}]))
        == "ab"
    )
    assert extract_a1_stream_chunk_text(None) == ""


def test_solution_stream_delta_reveals_only_solution_content_across_chunks():
    from biomni.agent.response_parser import consume_a1_solution_stream_delta, flush_a1_solution_stream_delta

    state = {"inside": False, "closed": False, "buffer": ""}

    assert consume_a1_solution_stream_delta("thinking <sol", state) == ""
    assert consume_a1_solution_stream_delta("ution>hel", state) == ""
    assert consume_a1_solution_stream_delta("lo</sol", state) == ""
    assert consume_a1_solution_stream_delta("ution> ignored", state) == "hello"
    assert flush_a1_solution_stream_delta(state) == ""


def test_solution_stream_delta_aborts_when_execute_or_tool_call_appears():
    from biomni.agent.response_parser import consume_a1_solution_stream_delta, flush_a1_solution_stream_delta

    state = {"inside": False, "closed": False, "buffer": ""}
    assert consume_a1_solution_stream_delta("<solution> leaked text <tool_call>", state) == ""
    assert state.get("aborted") is True
    assert consume_a1_solution_stream_delta("print('execute')</execute>", state) == ""
    assert flush_a1_solution_stream_delta(state) == ""


def test_extract_last_xml_tag_returns_last_complete_or_open_value():
    from biomni.agent.response_parser import extract_last_a1_xml_tag

    assert extract_last_a1_xml_tag("<solution>old</solution> text <solution>new</solution>", "solution") == "new"
    assert extract_last_a1_xml_tag("prefix <solution>open value", "solution") == "open value"
    assert extract_last_a1_xml_tag("no tags", "solution") is None
    assert extract_last_a1_xml_tag(None, "solution") is None


def test_nested_solution_restart_keeps_first_answer_not_duplicate_draft():
    from biomni.agent.response_parser import normalize_a1_model_response_content
    from biomni.agent.runtime_adapter import BiomniRuntimeAdapter

    class NestedA1:
        def go_stream(self, prompt):
            yield {
                "output": normalize_a1_model_response_content(
                    "<solution>first clean<solution>duplicate draft PROVIDER_TAIL</solution>"
                )
            }

    adapter = BiomniRuntimeAdapter(a1_factory=NestedA1, session_id="s")
    final = next(e for e in adapter.stream_message("explain") if e.type == "final_answer")
    assert final.content == "first clean"
    assert (
        normalize_a1_model_response_content("<solution>first clean<solution>duplicate draft PROVIDER_TAIL</solution>")
        == "<solution>first clean</solution>"
    )


def test_nested_solution_stream_restart_never_leaks_raw_tags_across_chunk_boundaries():
    from biomni.agent.response_parser import consume_a1_solution_stream_delta, flush_a1_solution_stream_delta

    raw = "<solution>first clean<solution>duplicate PROVIDER_TAIL</solution>"
    for chunk_size in (1, 2, 8, 10, len(raw)):
        state = {}
        visible = "".join(
            consume_a1_solution_stream_delta(raw[i : i + chunk_size], state) for i in range(0, len(raw), chunk_size)
        )
        visible += flush_a1_solution_stream_delta(state)
        assert visible == "first clean", (chunk_size, visible)
        assert state["closed"] is True


def test_separately_closed_solutions_keep_existing_last_complete_final_behavior():
    from biomni.agent.response_parser import normalize_a1_model_response_content
    from biomni.agent.runtime_adapter import extract_legacy_solution

    raw = "<solution>old</solution><solution>new</solution>"
    assert normalize_a1_model_response_content(raw) == raw
    assert extract_legacy_solution(raw) == "new"


def test_nested_solution_repair_does_not_displace_execution_or_escaped_literal_markup():
    from biomni.agent.response_parser import normalize_a1_model_response_content

    raw = "<execute>print(1)</execute><solution>unexecuted<solution>draft</solution>"
    assert normalize_a1_model_response_content(raw) == "<execute>print(1)</execute>"
    literal = "<solution>Example: `&lt;solution&gt;answer&lt;/solution&gt;`</solution>"
    assert normalize_a1_model_response_content(literal) == literal


def test_inline_solution_mention_stream_preserves_existing_behavior_for_every_chunk_size():
    from biomni.agent.response_parser import consume_a1_solution_stream_delta, flush_a1_solution_stream_delta

    raw = "prefix explanatory prose uses <solution> tag\n<solution>4</solution>"
    for chunk_size in range(1, len(raw) + 1):
        state = {}
        visible = "".join(
            consume_a1_solution_stream_delta(raw[i : i + chunk_size], state) for i in range(0, len(raw), chunk_size)
        )
        visible += flush_a1_solution_stream_delta(state)
        assert visible == " tag\n<solution>4", (chunk_size, visible)
