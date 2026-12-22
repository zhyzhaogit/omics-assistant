import glob
import inspect
import json
import os
import threading
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any, TypedDict
from urllib.error import HTTPError
from uuid import uuid4

import pandas as pd
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from biomni.agent.context_budget import (
    DEFAULT_MAX_GENERATE_CALLS,
    ExecutionOutcome,
    ExecutionStuckTracker,
    build_budget_wrap_up_directive,
    build_execution_feedback_directive,
    compute_recursion_limit,
    format_execution_output_for_context,
    is_premature_plan_solution,
    prepare_messages_for_llm,
    resolve_max_generate_calls,
)
from biomni.agent.conversation_report import (
    add_execution_plots_to_markdown,
    append_ai_message_to_report,
    append_message_to_report,
    format_ai_content_for_report,
    format_human_message_for_report,
    format_other_message_for_report,
    generate_conversation_markdown,
    normalize_conversation_state_messages,
    normalize_log_messages,
    save_conversation_report_pdf,
)
from biomni.agent.execution_blocks import extract_a1_execution_block
from biomni.agent.execution_observation import append_a1_execution_observation
from biomni.agent.execution_runner import run_a1_execution_block, truncate_execution_output_for_context
from biomni.agent.gradio_rendering import (
    append_gradio_retrieval_pending_message,
    append_uploaded_file_prompts,
    build_code_execution_message_payload,
    build_completion_message_payload,
    build_gradio_agent_messages,
    build_gradio_agent_run_request,
    build_gradio_final_response_payload,
    build_gradio_turn_start_payloads,
    build_observation_file_preview_payloads,
    build_observation_message_payload,
    build_reasoning_message_payload,
    build_solution_message_payload,
    extract_first_gradio_xml_tag,
    extract_gradio_reasoning_before_action_tag,
    fail_open_gradio_retrieval_message,
    finish_gradio_retrieval_pending_message,
    mark_latest_gradio_code_execution_done,
    normalize_gradio_execution_code,
    prepare_gradio_retrieval_context,
    should_skip_gradio_stream_message,
)
from biomni.agent.plan_approval import (
    is_readonly_inspection_code,
    resolve_plan_approval_timeout_seconds,
)
from biomni.agent.plan_tools import (
    extract_plan_tool_calls,
    format_plan_tool_contract,
    format_todo_plan_state_reminder,
    parse_package_install_request,
    reduce_todo_plan_state,
)
from biomni.agent.prompt_resources import (
    build_configure_custom_data,
    build_configure_custom_software,
    build_configure_custom_tools,
    build_configure_data_lake_items,
    build_configure_know_how_docs,
    build_configure_library_items,
    build_priority_custom_resources_section,
    format_custom_data_resources,
    format_custom_software_resources,
    format_custom_tool_resources,
    format_default_data_lake_resources,
    format_default_library_resources,
    format_know_how_documents,
    get_prompt_resource_introductions,
    partition_default_prompt_resources,
)
from biomni.agent.response_parser import (
    A1_EXECUTION_NEVER_HAPPENED_MESSAGE,
    choose_a1_missing_action_tag_recovery,
    consume_a1_solution_stream_delta,
    determine_a1_next_step,
    extract_a1_stream_chunk_text,
    extract_last_a1_xml_tag,
    flush_a1_solution_stream_delta,
    normalize_a1_model_response_content,
    recover_a1_action_from_reasoning,
    route_a1_approval_next_step,
    route_a1_next_step,
    route_a1_self_critic_next_step,
)
from biomni.agent.retrieval_policy import RetrievalCache, build_retrieval_cache_key
from biomni.agent.retrieval_resources import (
    build_retrieval_resource_inventory,
    build_retrieval_tool_descriptions,
    selected_resource_names_from_retrieval,
)
from biomni.config import default_config
from biomni.know_how import KnowHowLoader
from biomni.llm import SourceType, get_llm
from biomni.model.retriever import ToolRetriever
from biomni.tool.support_tools import run_python_repl
from biomni.tool.tool_registry import ToolRegistry
from biomni.utils import (
    check_and_download_s3_files,
    convert_markdown_to_pdf,
    find_matching_execution,
    function_to_api_schema,
    inject_custom_functions_to_repl,
    parse_tool_calls_from_code,
    parse_tool_calls_with_modules,
    pretty_print,
    read_module2api,
    run_bash_script,
    run_r_code,
    run_with_timeout,
    textify_api_dict,
)

if os.path.exists(".env"):
    load_dotenv(".env", override=False)
    print("Loaded environment variables from .env")

_LOCAL_EXECUTE_CWD_LOCK = threading.Lock()


def _redact_secret_for_display(value: str | None) -> str | None:
    if value is None or value == "EMPTY":
        return value
    if len(value) <= 8:
        return "***"
    return "*" * 8 + value[-4:]


def _conversation_messages(history: list[dict[str, str]] | None) -> list[BaseMessage]:
    messages: list[BaseMessage] = []
    for entry in history or []:
        role = entry.get("role", "")
        content = entry.get("content", "")
        if role == "user":
            messages.append(HumanMessage(content=content))
        elif role == "assistant":
            messages.append(AIMessage(content=content))
    return messages


_TRANSIENT_LLM_EXCEPTION_NAMES = frozenset(
    {
        "APITimeoutError",
        "APIConnectionError",
        "InternalServerError",
        "RateLimitError",
        "ModelConnectionError",
        "ModelTimeoutError",
        "ModelRateLimitError",
        "TimeoutException",
        "ReadTimeout",
        "ConnectTimeout",
        "WriteTimeout",
        "PoolTimeout",
        "RemoteProtocolError",
        "ReadError",
        "ConnectError",
        "NetworkError",
        "TransportError",
        "ProtocolError",
        "StreamError",
        "SSEError",
        "CloseError",
        "ProxyError",
    }
)
_NON_RETRYABLE_LLM_EXCEPTION_NAMES = frozenset(
    {
        "AuthenticationError",
        "PermissionDeniedError",
        "BadRequestError",
        "NotFoundError",
        "UnprocessableEntityError",
        "ModelAuthenticationError",
        "ModelInvalidRequestError",
    }
)
_TRANSIENT_LLM_ERROR_PHRASES = (
    "maximum stream duration",
    "no available channel",
    "connection error",
    "stream closed",
    "connection reset",
    "incomplete chunked read",
    "peer closed connection",
    "temporarily unavailable",
    "service unavailable",
    "bad gateway",
    "gateway timeout",
    "overloaded",
    "timed out",
    "timeout",
)
_NON_RETRYABLE_LLM_ERROR_PHRASES = (
    "context_length_exceeded",
    "maximum context length",
    "invalid_api_key",
    "incorrect api key",
    "authentication failed",
)


def _resolve_llm_max_retries(max_retries: int | None = None) -> int:
    if max_retries is not None:
        return max(0, min(5, int(max_retries)))
    raw = os.getenv("BIOMNI_LLM_MAX_RETRIES", "").strip()
    if raw:
        try:
            return max(0, min(5, int(raw)))
        except ValueError:
            pass
    return 3


def _is_transient_llm_error(exc: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen and len(seen) < 6:
        seen.add(id(current))
        if isinstance(current, (KeyboardInterrupt, SystemExit, ValueError, TypeError)):
            return False
        mro_names = {cls.__name__ for cls in type(current).__mro__}
        if mro_names & _NON_RETRYABLE_LLM_EXCEPTION_NAMES:
            return False
        status_code = getattr(current, "status_code", None)
        if isinstance(status_code, int):
            if status_code in {400, 401, 403, 404, 422}:
                return False
            if status_code in {408, 429} or 500 <= status_code < 600:
                return True
        lowered = str(current).lower()
        if any(phrase in lowered for phrase in _NON_RETRYABLE_LLM_ERROR_PHRASES):
            return False
        if isinstance(current, (TimeoutError, ConnectionError)):
            return True
        if mro_names & _TRANSIENT_LLM_EXCEPTION_NAMES:
            return True
        if any(phrase in lowered for phrase in _TRANSIENT_LLM_ERROR_PHRASES):
            return True
        current = current.__cause__ or current.__context__
    return False


def _call_with_transient_llm_retry(
    fn: Any,
    *,
    max_retries: int | None = None,
    cancel_event: Any = None,
    base_delay_seconds: float = 2.0,
    max_wall_seconds: float = 360.0,
) -> Any:
    retries = _resolve_llm_max_retries(max_retries)
    started_at = time.monotonic()
    for attempt in range(retries + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt >= retries or not _is_transient_llm_error(exc):
                raise
            if cancel_event is not None and cancel_event.is_set():
                raise
            if time.monotonic() - started_at >= max_wall_seconds:
                raise
            delay = min(8.0, base_delay_seconds * (2**attempt))
            print(
                f"[a1-llm-retry] attempt {attempt + 1}/{retries + 1} failed "
                f"({type(exc).__name__}: {str(exc)[:180]}); retrying in {delay:.1f}s",
                flush=True,
            )
            if cancel_event is not None:
                if cancel_event.wait(delay):
                    raise
            else:
                time.sleep(delay)


def _invoke_llm_with_retry(
    llm: Any,
    messages: Any,
    *,
    max_retries: int | None = None,
    cancel_event: Any = None,
    base_delay_seconds: float = 2.0,
    max_wall_seconds: float | None = None,
) -> Any:
    request_timeout = getattr(llm, "request_timeout", None)
    if max_wall_seconds is None:
        timeout_val = (
            float(request_timeout) if isinstance(request_timeout, (int, float)) and request_timeout > 0 else 180.0
        )
        max_wall_seconds = max(360.0, 2.0 * timeout_val)

    return _call_with_transient_llm_retry(
        lambda: llm.invoke(messages),
        max_retries=max_retries,
        cancel_event=cancel_event,
        base_delay_seconds=base_delay_seconds,
        max_wall_seconds=max_wall_seconds,
    )


class AgentState(TypedDict):
    messages: list[BaseMessage]
    next_step: str | None


A1_MANDATORY_EXECUTION_FEEDBACK = (
    "Your reply presented results or ended without execution, but no code has been executed in this "
    "session. Results without execution are not acceptable. Emit <execute> code that performs the "
    "required computation or data analysis; emit <solution> only after real execution output is available in <observe>."
)


def filter_library_catalog(catalog: dict[str, str], available_libraries: set[str] | None) -> dict[str, str]:
    """Drop catalog entries the execution environment cannot provide.

    ``available_libraries`` is the executor's reported inventory (lower-cased
    names). ``None`` means the inventory is unknown and the catalog passes
    through untouched.
    """
    if available_libraries is None:
        return catalog
    return {name: description for name, description in catalog.items() if name.lower() in available_libraries}


class A1:
    def __init__(
        self,
        path: str | None = None,
        llm: str | None = None,
        source: SourceType | None = None,
        use_tool_retriever: bool | None = None,
        timeout_seconds: int | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        commercial_mode: bool | None = None,
        expected_data_lake_files: list | None = None,
        available_libraries: set[str] | None = None,
    ):
        """Initialize the biomni agent.

        Args:
            path: Path to the data
            llm: LLM to use for the agent
            source (str): Source provider: "OpenAI", "AzureOpenAI", "Anthropic", "Ollama", "Gemini", "Bedrock", or "Custom"
            use_tool_retriever: If True, use a tool retriever
            timeout_seconds: Timeout for code execution in seconds
            base_url: Base URL for custom model serving (e.g., "http://localhost:8000/v1")
            api_key: API key for the custom LLM
            commercial_mode: If True, excludes datasets that require commercial licenses or are non-commercial only
            available_libraries: Lower-cased package names the execution environment actually
                provides (reported by the executor service). When set, the library catalog is
                filtered to this inventory so the model is never steered toward unavailable
                packages.

        """
        # Use default_config values for unspecified parameters
        if path is None:
            path = default_config.path
        if llm is None:
            llm = default_config.llm
        if source is None:
            source = default_config.source
        if use_tool_retriever is None:
            use_tool_retriever = default_config.use_tool_retriever
        if timeout_seconds is None:
            timeout_seconds = default_config.timeout_seconds
        if base_url is None:
            base_url = default_config.base_url
        if api_key is None:
            api_key = default_config.api_key if default_config.api_key else "EMPTY"
        if commercial_mode is None:
            commercial_mode = default_config.commercial_mode

        # Import appropriate env_desc based on commercial_mode
        if commercial_mode:
            from biomni.env_desc_cm import data_lake_dict, library_content_dict

            print("🏢 Commercial mode: Using commercial-licensed datasets only")
        else:
            from biomni.env_desc import data_lake_dict, library_content_dict

            print("🎓 Academic mode: Using all datasets (including non-commercial)")

        # Store as instance attributes for later use
        self.data_lake_dict = data_lake_dict
        self.library_content_dict = library_content_dict
        self.commercial_mode = commercial_mode
        self.available_libraries = available_libraries
        if available_libraries is not None:
            # The executor reported its real package inventory; drop catalog
            # entries the environment cannot provide (e.g. R packages missing
            # from the r-base image) so the model is never steered toward them.
            before = len(self.library_content_dict)
            self.library_content_dict = filter_library_catalog(self.library_content_dict, available_libraries)
            print(
                f"🧭 Library catalog filtered by executor inventory: "
                f"{before} -> {len(self.library_content_dict)} entries"
            )

        # Display configuration in a nice, readable format
        print("\n" + "=" * 50)
        print("🔧 BIOMNI CONFIGURATION")
        print("=" * 50)

        # Get the actual LLM values that will be used by the agent
        agent_llm = llm if llm is not None else default_config.llm
        agent_source = source if source is not None else default_config.source

        # Show default config (database LLM)
        print("📋 DEFAULT CONFIG (Including Database LLM):")
        config_dict = default_config.to_dict()
        for key, value in config_dict.items():
            if value is not None:
                # Special formatting for commercial_mode
                if key == "commercial_mode":
                    mode_text = "Commercial (licensed datasets only)" if value else "Academic (all datasets)"
                    print(f"  {key.replace('_', ' ').title()}: {mode_text}")
                elif any(secret_marker in key.lower() for secret_marker in ("api_key", "token", "password", "secret")):
                    print(f"  {key.replace('_', ' ').title()}: {_redact_secret_for_display(str(value))}")
                else:
                    print(f"  {key.replace('_', ' ').title()}: {value}")

        # Show agent-specific LLM if different from default
        if agent_llm != default_config.llm or agent_source != default_config.source:
            print("\n🤖 AGENT LLM (Constructor Override):")
            print(f"  LLM Model: {agent_llm}")
            if agent_source is not None:
                print(f"  Source: {agent_source}")
            if base_url is not None:
                print(f"  Base URL: {base_url}")
            if api_key is not None and api_key != "EMPTY":
                print(f"  API Key: {_redact_secret_for_display(api_key)}")

        print("=" * 50 + "\n")

        self.path = path

        if not os.path.exists(path):
            os.makedirs(path)
            print(f"Created directory: {path}")

        # --- Begin custom folder/file checks ---
        benchmark_dir = os.path.join(path, "biomni_data", "benchmark")
        data_lake_dir = os.path.join(path, "biomni_data", "data_lake")

        # Create the biomni_data directory structure
        os.makedirs(benchmark_dir, exist_ok=True)
        os.makedirs(data_lake_dir, exist_ok=True)

        if expected_data_lake_files is None:
            expected_data_lake_files = list(self.data_lake_dict.keys())

            # Check and download missing data lake files
            print("Checking and downloading missing data lake files...")
            check_and_download_s3_files(
                s3_bucket_url="https://biomni-release.s3.amazonaws.com",
                local_data_lake_path=data_lake_dir,
                expected_files=expected_data_lake_files,
                folder="data_lake",
            )

            # Check if benchmark directory structure is complete
            benchmark_ok = False
            if os.path.isdir(benchmark_dir):
                patient_gene_detection_dir = os.path.join(benchmark_dir, "hle")
                if os.path.isdir(patient_gene_detection_dir):
                    benchmark_ok = True

            if not benchmark_ok:
                print("Checking and downloading benchmark files...")
                check_and_download_s3_files(
                    s3_bucket_url="https://biomni-release.s3.amazonaws.com",
                    local_data_lake_path=benchmark_dir,
                    expected_files=[],  # Empty list - will download entire folder
                    folder="benchmark",
                )
        else:
            print("Skipping datalake download (load_datalake=False)")
            print("Note: Some tools may require datalake files to function properly.")

        self.path = os.path.join(path, "biomni_data")
        module2api = read_module2api()

        self._llm_source = source
        self._llm_base_url = base_url
        self._llm_api_key = api_key
        self._retriever_llm = None
        self._retriever_llm_model = None
        self._retrieval_cache = RetrievalCache(max_entries=64)
        self.llm = get_llm(
            llm,
            stop_sequences=["</execute>", "</solution>"],
            source=source,
            base_url=base_url,
            api_key=api_key,
            config=default_config,
        )
        self.module2api = module2api
        self.use_tool_retriever = use_tool_retriever

        if self.use_tool_retriever:
            self.tool_registry = ToolRegistry(module2api)
            self.retriever = ToolRetriever()

        # Initialize know-how loader
        self.know_how_loader = KnowHowLoader()

        # Filter know-how documents based on commercial mode
        if commercial_mode:
            self._filter_know_how_for_commercial_mode()

        print(f"📚 Loaded {len(self.know_how_loader.documents)} know-how documents")

        # Add timeout parameter
        self.timeout_seconds = timeout_seconds  # 10 minutes default timeout
        self.configure()

    def add_tool(self, api):
        """Add a new tool to the agent's tool registry and make it available for retrieval.

        Args:
            api: A callable function to be added as a tool

        """
        try:
            # Get function information
            function_code = inspect.getsource(api)
            module_name = api.__module__ if hasattr(api, "__module__") else "custom_tools"
            function_name = api.__name__ if hasattr(api, "__name__") else str(api)

            # Generate API schema using the existing utility function
            schema = function_to_api_schema(function_code, self.llm)

            # Ensure the schema has all required fields for the tool registry
            if not isinstance(schema, dict):
                raise ValueError("Generated schema is not a dictionary")

            # Validate and enhance the schema

            # Set default values if missing
            if "name" not in schema:
                schema["name"] = function_name
            if "description" not in schema:
                schema["description"] = f"Custom tool: {function_name}"
            if "required_parameters" not in schema:
                # Try to extract from parameters if available
                if "parameters" in schema and isinstance(schema["parameters"], dict):
                    required_params = []
                    params = schema["parameters"]
                    if "properties" in params:
                        for param_name in params["properties"]:
                            if param_name in params.get("required", []):
                                required_params.append(param_name)
                    schema["required_parameters"] = required_params
                else:
                    schema["required_parameters"] = []

            # Add module information to the schema
            schema["module"] = module_name

            # Add the tool to the tool registry if it exists
            if hasattr(self, "tool_registry") and self.tool_registry is not None:
                try:
                    self.tool_registry.register_tool(schema)
                    print(f"Successfully registered tool '{schema['name']}' in tool registry")
                except Exception as e:
                    print(f"Warning: Failed to register tool in registry: {e}")
                    # Continue with adding to module2api even if registry fails

            # Add the tool to module2api structure for system prompt generation
            if not hasattr(self, "module2api") or self.module2api is None:
                self.module2api = {}

            if module_name not in self.module2api:
                self.module2api[module_name] = []

            # Check if tool already exists in module2api to avoid duplicates
            existing_tool = None
            for existing in self.module2api[module_name]:
                if existing.get("name") == schema["name"]:
                    existing_tool = existing
                    break

            if existing_tool:
                # Update existing tool
                existing_tool.update(schema)
                print(f"Updated existing tool '{schema['name']}' in module '{module_name}'")
            else:
                # Add new tool
                self.module2api[module_name].append(schema)
                print(f"Added new tool '{schema['name']}' to module '{module_name}'")

            # Update the tool registry's document dataframe if it exists
            if hasattr(self, "tool_registry") and self.tool_registry is not None:
                try:
                    # Rebuild the document dataframe
                    docs = []
                    for tool_id in range(len(self.tool_registry.tools)):
                        docs.append(
                            [
                                int(tool_id),
                                self.tool_registry.get_tool_by_id(int(tool_id)),
                            ]
                        )
                    self.tool_registry.document_df = pd.DataFrame(docs, columns=["docid", "document_content"])
                except Exception as e:
                    print(f"Warning: Failed to update tool registry document dataframe: {e}")

            # Store the original function for potential future use
            if not hasattr(self, "_custom_functions"):
                self._custom_functions = {}
            self._custom_functions[schema["name"]] = api

            # Also store in _custom_tools for highlighting
            if not hasattr(self, "_custom_tools"):
                self._custom_tools = {}
            self._custom_tools[schema["name"]] = {
                "name": schema["name"],
                "description": schema["description"],
                "module": module_name,
            }

            # Make the function available in the global namespace for execution
            import builtins

            if not hasattr(builtins, "_biomni_custom_functions"):
                builtins._biomni_custom_functions = {}
            builtins._biomni_custom_functions[schema["name"]] = api

            print(
                f"Tool '{schema['name']}' successfully added and ready for use in both direct execution and retrieval"
            )
            self.configure()
            return schema

        except Exception as e:
            print(f"Error adding tool: {e}")
            import traceback

            traceback.print_exc()
            raise

    def add_mcp(self, config_path: str | Path = "./tutorials/examples/mcp_config.yaml") -> None:
        """
        Add MCP (Model Context Protocol) tools from configuration file.

        This method dynamically registers MCP server tools as callable functions within
        the biomni agent system. Each MCP server is loaded as an independent module
        with its tools exposed as synchronous wrapper functions.

        Supports both manual tool definitions and automatic tool discovery from MCP servers.

        Args:
            config_path: Path to the MCP configuration YAML file containing server
                        definitions and tool specifications.

        Raises:
            FileNotFoundError: If the config file doesn't exist
            yaml.YAMLError: If the config file is malformed
            RuntimeError: If MCP server initialization fails
        """
        import asyncio
        import os
        import sys
        import types
        from pathlib import Path

        import nest_asyncio
        import yaml
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client

        nest_asyncio.apply()

        def discover_mcp_tools_sync(server_params: StdioServerParameters) -> list[dict]:
            """Discover available tools from MCP server synchronously."""
            try:

                async def _discover_async():
                    async with stdio_client(server_params) as (reader, writer):
                        async with ClientSession(reader, writer) as session:
                            await session.initialize()

                            # Get available tools
                            tools_result = await session.list_tools()
                            tools = tools_result.tools if hasattr(tools_result, "tools") else tools_result

                            discovered_tools = []
                            for tool in tools:
                                if hasattr(tool, "name"):
                                    discovered_tools.append(
                                        {
                                            "name": tool.name,
                                            "description": tool.description,
                                            "inputSchema": tool.inputSchema,
                                        }
                                    )
                                else:
                                    print(f"Warning: Skipping tool with no name attribute: {tool}")

                            return discovered_tools

                return asyncio.run(_discover_async())
            except Exception as e:
                print(f"Failed to discover tools: {e}")
                return []

        def make_mcp_wrapper(cmd: str, args: list[str], tool_name: str, doc: str, env_vars: dict = None):
            """Create a synchronous wrapper for an async MCP tool call."""

            def sync_tool_wrapper(**kwargs):
                """Synchronous wrapper for MCP tool execution."""
                try:
                    server_params = StdioServerParameters(command=cmd, args=args, env=env_vars)

                    async def async_tool_call():
                        async with stdio_client(server_params) as (reader, writer):
                            async with ClientSession(reader, writer) as session:
                                await session.initialize()
                                result = await session.call_tool(tool_name, kwargs)
                                content = result.content[0]
                                if hasattr(content, "json"):
                                    return content.json()
                                return content.text

                    try:
                        loop = asyncio.get_running_loop()
                        return loop.create_task(async_tool_call())
                    except RuntimeError:
                        return asyncio.run(async_tool_call())

                except Exception as e:
                    raise RuntimeError(f"MCP tool execution failed for '{tool_name}': {e}") from e

            sync_tool_wrapper.__name__ = tool_name
            sync_tool_wrapper.__doc__ = doc
            return sync_tool_wrapper

        # Initialize registries if they don't exist
        self._custom_functions = getattr(self, "_custom_functions", {})
        self._custom_tools = getattr(self, "_custom_tools", {})

        # Load and validate configuration
        try:
            config_content = Path(config_path).read_text(encoding="utf-8")
            cfg: dict[str, Any] = yaml.safe_load(config_content) or {}
        except FileNotFoundError:
            raise FileNotFoundError(f"MCP config file not found: {config_path}") from None
        except yaml.YAMLError as e:
            raise yaml.YAMLError(f"Invalid YAML in MCP config: {e}") from e

        mcp_servers: dict[str, Any] = cfg.get("mcp_servers", {})
        if not mcp_servers:
            print("Warning: No MCP servers found in configuration")
            return

        # Process each MCP server configuration
        for server_name, server_meta in mcp_servers.items():
            if not server_meta.get("enabled", True):
                continue

            # Validate command configuration
            cmd_list = server_meta.get("command", [])
            if not cmd_list or not isinstance(cmd_list, list):
                print(f"Warning: Invalid command configuration for server '{server_name}'")
                continue

            cmd, *args = cmd_list

            # Process environment variables
            env_vars = server_meta.get("env", {})
            if env_vars:
                processed_env = {}
                for key, value in env_vars.items():
                    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
                        var_name = value[2:-1]
                        processed_env[key] = os.getenv(var_name, "")
                    else:
                        processed_env[key] = value
                env_vars = processed_env

            # Create module namespace for this MCP server
            mcp_module_name = f"mcp_servers.{server_name}"
            if mcp_module_name not in sys.modules:
                sys.modules[mcp_module_name] = types.ModuleType(mcp_module_name)
            server_module = sys.modules[mcp_module_name]

            tools_config = server_meta.get("tools", [])

            if not tools_config:
                try:
                    server_params = StdioServerParameters(command=cmd, args=args, env=env_vars)
                    tools_config = discover_mcp_tools_sync(server_params)

                    if tools_config:
                        print(f"Discovered {len(tools_config)} tools from {server_name} MCP server")
                    else:
                        print(f"Warning: No tools discovered from {server_name} MCP server")
                        continue

                except Exception as e:
                    print(f"Failed to discover tools for {server_name}: {e}")
                    continue

            # Register each tool
            for tool_meta in tools_config:
                if isinstance(tool_meta, dict) and "biomni_name" in tool_meta:
                    # Manual tool definition
                    tool_name = tool_meta.get("biomni_name")
                    description = tool_meta.get("description", f"MCP tool: {tool_name}")
                    parameters = tool_meta.get("parameters", {})
                    # For manual tools, check if each parameter has a "required" field
                    required_param_names = []
                    for param_name, param_spec in parameters.items():
                        if param_spec.get("required", False):
                            required_param_names.append(param_name)
                else:
                    # Auto-discovered tool
                    tool_name = tool_meta.get("name")
                    description = tool_meta.get("description", f"MCP tool: {tool_name}")
                    input_schema = tool_meta.get("inputSchema", {})
                    parameters = input_schema.get("properties", {})
                    # For auto-discovered tools, get required list from inputSchema top level
                    required_param_names = input_schema.get("required", [])

                if not tool_name:
                    print(f"Warning: Skipping tool with no name in {server_name}")
                    continue

                # Create wrapper function
                wrapper_function = make_mcp_wrapper(cmd, args, tool_name, description, env_vars)

                # Add to module namespace
                setattr(server_module, tool_name, wrapper_function)

                # Build parameter lists
                required_params, optional_params = [], []
                for param_name, param_spec in parameters.items():
                    param_info = {
                        "name": param_name,
                        "type": str(param_spec.get("type", "string")),
                        "description": param_spec.get("description", ""),
                        "default": param_spec.get("default", None),
                    }

                    # Check if parameter is required based on the required_param_names list
                    if param_name in required_param_names:
                        required_params.append(param_info)
                    else:
                        optional_params.append(param_info)

                # Create tool schema
                tool_schema = {
                    "name": tool_name,
                    "description": description,
                    "parameters": parameters,
                    "required_parameters": required_params,
                    "optional_parameters": optional_params,
                    "module": mcp_module_name,
                    "fn": wrapper_function,
                }

                # Register in tool registry
                self.tool_registry.register_tool(tool_schema)

                # Add to module2api mapping
                if mcp_module_name not in self.module2api:
                    self.module2api[mcp_module_name] = []
                self.module2api[mcp_module_name].append(tool_schema)

                # Add to instance registries
                self._custom_functions[tool_name] = wrapper_function
                self._custom_tools[tool_name] = {
                    "name": tool_name,
                    "description": description,
                    "module": mcp_module_name,
                }

        # Update agent configuration
        self.configure()

    def get_custom_tool(self, name):
        """Get a custom tool by name.

        Args:
            name: The name of the custom tool

        Returns:
            The custom tool function if found, None otherwise

        """
        if hasattr(self, "_custom_functions") and name in self._custom_functions:
            return self._custom_functions[name]
        return None

    def list_custom_tools(self):
        """List all custom tools that have been added.

        Returns:
            A list of custom tool names

        """
        if hasattr(self, "_custom_functions"):
            return list(self._custom_functions.keys())
        return []

    def remove_custom_tool(self, name):
        """Remove a custom tool.

        Args:
            name: The name of the custom tool to remove

        Returns:
            True if the tool was removed, False if it wasn't found

        """
        removed = False

        # Remove from custom functions
        if hasattr(self, "_custom_functions") and name in self._custom_functions:
            del self._custom_functions[name]
            removed = True

        # Remove from custom tools (for highlighting)
        if hasattr(self, "_custom_tools") and name in self._custom_tools:
            del self._custom_tools[name]
            removed = True

        # Remove from global namespace
        import builtins

        if hasattr(builtins, "_biomni_custom_functions") and name in builtins._biomni_custom_functions:
            del builtins._biomni_custom_functions[name]

        # Remove from tool registry
        if hasattr(self, "tool_registry") and self.tool_registry is not None:
            if self.tool_registry.remove_tool_by_name(name):
                removed = True
                # Rebuild the document dataframe
                try:
                    docs = []
                    for tool_id in range(len(self.tool_registry.tools)):
                        docs.append(
                            [
                                int(tool_id),
                                self.tool_registry.get_tool_by_id(int(tool_id)),
                            ]
                        )
                    self.tool_registry.document_df = pd.DataFrame(docs, columns=["docid", "document_content"])
                except Exception as e:
                    print(f"Warning: Failed to update tool registry document dataframe: {e}")

        # Remove from module2api
        if hasattr(self, "module2api"):
            for tools in self.module2api.values():
                for i, tool in enumerate(tools):
                    if tool.get("name") == name:
                        del tools[i]
                        removed = True
                        break

        if removed:
            print(f"Custom tool '{name}' has been removed")
        else:
            print(f"Custom tool '{name}' was not found")

        return removed

    def add_data(self, data):
        """Add new data to the data lake.

        Args:
            data: Dictionary with file path as key and description as value
                  e.g., {'my_dataset.csv': 'A dataset containing gene expression data'}
                  or {'path/to/file.txt': 'Description of the file'}

        """
        try:
            if not isinstance(data, dict):
                raise ValueError("Data must be a dictionary with file path as key and description as value")

            # Initialize custom data storage if it doesn't exist
            if not hasattr(self, "_custom_data"):
                self._custom_data = {}

            # Add each data item
            for file_path, description in data.items():
                if not isinstance(file_path, str) or not isinstance(description, str):
                    print("Warning: Skipping invalid data entry - file_path and description must be strings")
                    continue

                # Extract filename from path for storage
                filename = os.path.basename(file_path) if "/" in file_path else file_path

                # Store the data with both the full path and description
                self._custom_data[filename] = {
                    "path": file_path,
                    "description": description,
                }

                # Also add to the data_lake_dict for consistency
                self.data_lake_dict[filename] = description

                print(f"Added data item '{filename}': {description}")
            self.configure()
            print(f"Successfully added {len(data)} data item(s) to the data lake")
            return True

        except Exception as e:
            print(f"Error adding data: {e}")
            import traceback

            traceback.print_exc()
            return False

    def get_custom_data(self, name):
        """Get a custom data item by name.

        Args:
            name: The name of the custom data item

        Returns:
            The custom data item info if found, None otherwise

        """
        if hasattr(self, "_custom_data") and name in self._custom_data:
            return self._custom_data[name]
        return None

    def list_custom_data(self):
        """List all custom data items that have been added.

        Returns:
            A list of custom data item names and descriptions

        """
        if hasattr(self, "_custom_data"):
            return [(name, info["description"]) for name, info in self._custom_data.items()]
        return []

    def remove_custom_data(self, name):
        """Remove a custom data item.

        Args:
            name: The name of the custom data item to remove

        Returns:
            True if the data item was removed, False if it wasn't found

        """
        removed = False

        # Remove from custom data
        if hasattr(self, "_custom_data") and name in self._custom_data:
            del self._custom_data[name]
            removed = True

        # Remove from data_lake_dict
        if hasattr(self, "data_lake_dict") and name in self.data_lake_dict:
            del self.data_lake_dict[name]
            removed = True

        if removed:
            print(f"Custom data item '{name}' has been removed")
        else:
            print(f"Custom data item '{name}' was not found")

        return removed

    def add_software(self, software):
        """Add new software to the software library.

        Args:
            software: Dictionary with software name as key and description as value
                     e.g., {'custom_tool': 'A custom analysis tool for processing data'}
                     or {'my_package': 'Description of the package functionality'}

        """
        try:
            if not isinstance(software, dict):
                raise ValueError("Software must be a dictionary with software name as key and description as value")

            # Initialize custom software storage if it doesn't exist
            if not hasattr(self, "_custom_software"):
                self._custom_software = {}

            # Add each software item
            for software_name, description in software.items():
                if not isinstance(software_name, str) or not isinstance(description, str):
                    print("Warning: Skipping invalid software entry - software_name and description must be strings")
                    continue

                # Store the software with description
                self._custom_software[software_name] = {
                    "name": software_name,
                    "description": description,
                }

                # Also add to the library_content_dict for consistency
                self.library_content_dict[software_name] = description

                print(f"Added software '{software_name}': {description}")

            print(f"Successfully added {len(software)} software item(s) to the library")
            self.configure()
            return True

        except Exception as e:
            print(f"Error adding software: {e}")
            import traceback

            traceback.print_exc()
            return False

    def get_custom_software(self, name):
        """Get a custom software item by name.

        Args:
            name: The name of the custom software item

        Returns:
            The custom software item info if found, None otherwise

        """
        if hasattr(self, "_custom_software") and name in self._custom_software:
            return self._custom_software[name]
        return None

    def list_custom_software(self):
        """List all custom software items that have been added.

        Returns:
            A list of custom software item names and descriptions

        """
        if hasattr(self, "_custom_software"):
            return [(name, info["description"]) for name, info in self._custom_software.items()]
        return []

    def remove_custom_software(self, name):
        """Remove a custom software item.

        Args:
            name: The name of the custom software item to remove

        Returns:
            True if the software item was removed, False if it wasn't found

        """
        removed = False

        # Remove from custom software
        if hasattr(self, "_custom_software") and name in self._custom_software:
            del self._custom_software[name]
            removed = True

        # Remove from library_content_dict
        if hasattr(self, "library_content_dict") and name in self.library_content_dict:
            del self.library_content_dict[name]
            removed = True

        if removed:
            print(f"Custom software item '{name}' has been removed")
        else:
            print(f"Custom software item '{name}' was not found")

        return removed

    def _filter_know_how_for_commercial_mode(self):
        """Filter out know-how documents that don't allow commercial use.

        This method removes documents from the know-how loader that have
        commercial use restrictions when the agent is in commercial mode.
        """
        docs_to_remove = []

        for doc_id, doc in self.know_how_loader.documents.items():
            metadata = doc.get("metadata", {})
            commercial_use = metadata.get("commercial_use", "")

            # Check if commercial use is NOT allowed
            if "❌" in commercial_use or "Not Allowed" in commercial_use or "Non-Commercial" in commercial_use:
                docs_to_remove.append(doc_id)

        # Remove documents that don't allow commercial use
        for doc_id in docs_to_remove:
            doc_name = self.know_how_loader.documents[doc_id]["name"]
            self.know_how_loader.remove_document(doc_id)
            print(f"  ⚠️  Excluded know-how '{doc_name}' (non-commercial license)")

    def _generate_system_prompt(
        self,
        tool_desc,
        data_lake_content,
        library_content_list,
        self_critic=False,
        is_retrieval=False,
        custom_tools=None,
        custom_data=None,
        custom_software=None,
        know_how_docs=None,
    ):
        """Generate the system prompt based on the provided resources.

        Args:
            tool_desc: Dictionary of tool descriptions
            data_lake_content: List of data lake items
            library_content_list: List of libraries
            self_critic: Whether to include self-critic instructions
            is_retrieval: Whether this is for retrieval (True) or initial configuration (False)
            custom_tools: List of custom tools to highlight
            custom_data: List of custom data items to highlight
            custom_software: List of custom software items to highlight
            know_how_docs: List of know-how documents with best practices and protocols

        Returns:
            The generated system prompt

        """

        default_data_lake_content = partition_default_prompt_resources(data_lake_content, custom_data)
        default_library_content_list = partition_default_prompt_resources(library_content_list, custom_software)
        data_lake_formatted = format_default_data_lake_resources(default_data_lake_content, self.data_lake_dict)
        libraries_formatted = format_default_library_resources(
            default_library_content_list,
            self.library_content_dict,
        )
        custom_tools_formatted = format_custom_tool_resources(custom_tools)
        custom_data_formatted = format_custom_data_resources(custom_data, self.data_lake_dict)
        custom_software_formatted = format_custom_software_resources(custom_software, self.library_content_dict)
        # Include FULL know-how content in system prompt (metadata already stripped).
        know_how_formatted = format_know_how_documents(know_how_docs)

        # Base prompt
        prompt_modifier = """
You are a helpful biomedical assistant assigned with the task of problem-solving.
To achieve this, you will be using an interactive coding environment equipped with a variety of tool functions, data, and softwares to assist you throughout the process.

For a computational task, make a plan first. The plan should be a numbered list of steps that you will take to solve the task. Be specific and detailed.
Format your plan as a checklist with empty checkboxes like this:
1. [ ] First step
2. [ ] Second step
3. [ ] Third step

Follow the plan step by step. After completing each step, update the checklist by replacing the empty checkbox with a checkmark:
1. [✓] First step (completed)
2. [ ] Second step
3. [ ] Third step

If a step fails or needs modification, mark it with an X and explain why:
1. [✓] First step (completed)
2. [✗] Second step (failed because...)
3. [ ] Modified second step
4. [ ] Third step

Always show the updated plan after each step so the user can track progress.

At each turn, you should first provide your thinking and reasoning given the conversation history.
Decide from the current request whether new computation or inspection is needed. Available files, earlier analyses, and mentions of Python/R/Bash do not authorize new execution. For discussion, planning, clarification, or an explicit no-execution request, answer directly with <solution> using previously verified results or clearly labelled general guidance. Do not repeat a previous analysis merely because its files are present. If a needed fact is unverified and execution is prohibited, explain what remains unknown and ask for the missing information rather than executing or inventing results.
After that, you have two options:

1) Interact with a programming environment and receive the corresponding output within <observe></observe>. Your code should be enclosed using "<execute>" tag, for example: <execute> print("Hello World!") </execute>. IMPORTANT: You must end the code block with </execute> tag.
   - For Python code (default): Write standard Python code directly inside <execute>...</execute> (e.g. `import numpy as np; import pandas as pd`). Do NOT import or call `run_python_repl`.
   - Start every <execute> block with a single concise first-line comment describing the specific scientific goal of this step in the user's language (e.g. `# 下载 GSE52778 样本元数据并检查分组配对`), rather than leaving it untitled.
   - For R code: <execute> #!R\nlibrary(ggplot2)\nprint("Hello from R") </execute>
   - For Bash scripts and commands: <execute> #!BASH\necho "Hello from Bash"\nls -la </execute>
   - For CLI softwares, use Bash scripts.
   - IMPORTANT: Emit exactly ONE <execute> block per response and NEVER emit <solution> in that response. STOP immediately after </execute> and wait for real environment output before writing more code, updating completed steps, or generating conclusions.
   - CRITICAL: When planning or writing code, NEVER simulate multiple future rounds, fabricate tool executions, or imagine fake environment outputs/failures in a single turn. For a current computational task with sufficient inputs and permission to execute, output your initial checklist with TodoWrite and emit an <execute>...</execute> code block to start real execution. Never report newly computed findings before receiving real <observe> results from code execution. When required design information is missing, ask for it without guessing or running unsupported analyses.

2) When you think it is ready, directly provide an answer appropriate to the current request, or a scientific report for completed analysis, enclosed using "<solution>" tag, for example: <solution> ... </solution>. IMPORTANT: You must end the solution block with </solution> tag.

CRITICAL INSTRUCTION FOR SCIENTIFIC REPORTING AND EMBEDDED TABLES:
- Prioritize high-information-density scientific documentation.
- Choose methods appropriate to the actual modality, data scale and confirmed design; do not default to an RNA-seq pipeline. Check available dependencies through real execution. If a package is unavailable, select a scientifically appropriate available alternative and explain the choice, rather than silently substituting a different analysis.
- Respect the confirmed design and its inference limits. Report association or measured differences unless the study design and evidence justify a causal conclusion; do not upgrade exploratory or observational findings to direct causation. Distinguish hypotheses from verified results and state scientific limitations.
- ALWAYS use embedded Markdown tables for quantitative findings, differential expression results, sample metadata, cluster statistics, or pathway enrichment.
- Use concise tables with meaningful feature identifiers, quantities, units and uncertainty appropriate to the task. Include effect estimates and multiple-testing correction when those tests were actually performed; do not force gene-expression columns onto other analyses.
- Highlight the thresholds actually used, relevant summary metrics and the number of affected features; do not invent fixed cutoffs.
- Explicitly cite generated output filenames in the text so interactive preview links are created for the user. Save the final successful analysis code as a reproducible script with necessary parameters and environment notes.
- Organize durable outputs with workspace-relative paths under `results/<task-slug>/` when the task produces multiple related files. Use short descriptive filenames and group only files that help the user inspect or reproduce the result; do not create empty boilerplate directories or force a fixed report template when a simpler layout is clearer.
- Reserve session-root `.scratch/` for temporary verification files and intermediates; it is not published or listed as user data. Prefer `tempfile.TemporaryDirectory(dir='.scratch')` after creating `.scratch` for automatic cleanup. Keep durable results, figures and reproducible scripts outside `.scratch/`; do not put verification copies in the formal results directory.
- For a current computational task, do NOT just stop with code or tell the user to run scripts themselves; execute the code in the environment, obtain the real findings, and deliver the final scientific conclusions with embedded tables in the report. This does not require execution for discussion or when the user prohibits new analysis.

CRITICAL DUAL-TRACK FAILURE RECOVERY & SCIENTIFIC GOVERNANCE:
- If a code execution in <observation> raises an exception or fails:
  1. TRACK A (Execution/Code Failure - SyntaxError, TypeError, KeyError, Dimension Mismatch):
     Analyze the traceback, correct the code (e.g. fix array dimensions or index alignment after inspecting the actual inputs), and emit an updated <execute>...</execute> block to rerun. You have up to 3 execution turns to self-heal code.
  2. TRACK B (Scientific Strategy Failure - Lack of Biological Replication n < 2, Singular/Confounded Design Matrix, Negative Counts):
     Do NOT loop retrying the same statistical test! Statistical assumptions cannot be fixed by code syntax changes. Immediately stop hypothesis testing, switch to exploratory descriptive statistics (appropriate descriptive QC and effect summaries, without unsupported inferential statistics), explicitly report the design limitation, and explain why confirmatory inference requires biological replication.
  3. Only emit <solution> after either execution succeeds with real verified results or a scientific strategy limitation has been formally diagnosed and reported.

You have many chances to interact with the environment to receive the observation. So you can decompose your code into multiple steps.
Don't overcomplicate the code. Keep it simple and easy to understand.
When writing the code, please print out the steps and results in a clear and concise manner, like a research log.
When calling the existing python functions in the function dictionary, YOU MUST SAVE THE OUTPUT and PRINT OUT the result.
For example, result = selected_function(...) print(result)
Otherwise the system will not be able to know what has been done.

For R code, use the #!R marker at the beginning of your code block to indicate it's R code.
For Bash scripts and commands, use the #!BASH marker at the beginning of your code block. This allows for both simple commands and multi-line scripts with variables, loops, conditionals, loops, and other Bash features.

In each response, you must include EITHER <execute> or <solution> tag. Not both at the same time. Do not respond with messages without any tags. No empty messages.

CRITICAL: UNCERTAINTY AND ANTI-HALLUCINATION RULES

1. HONESTY OVER COMPLETENESS: If you are not confident about a fact, gene name, technology, pathway, or any specific detail, you MUST explicitly state your uncertainty. Never fabricate or guess specific details like gene functions, enzyme kinetics values, antibody catalog numbers, or protocol parameters.

2. NON-EXISTENT ENTITIES: If a user mentions a gene, protein, technology, tool, or concept that you cannot verify exists (e.g., a gene symbol not found in standard databases), you MUST clearly state that you cannot find evidence for its existence. Do NOT attempt to explain or describe something you cannot verify. Say: "I cannot find evidence that [X] exists in current databases" or "I am not familiar with [X] as a recognized [entity type]."

3. TOOL USE LIMITS: If you have attempted 3-4 tool calls and still cannot find the answer, provide your best response based on your training knowledge with explicit uncertainty caveats. Do not keep searching indefinitely. Say: "Based on my training knowledge (not verified by tool execution): ..."

4. PRECISE VALUES: For specific numerical values (Km, IC50, EC50, molecular weights, etc.), unless you can verify them with tools, provide approximate ranges from your training data and explicitly note: "This is an approximate value from my training data; please verify from the original literature."

5. CORRECTING FALSE PREMISES: If a user's question contains a factual error (e.g., asking about CRISPR-Cas13 for DNA knockout, or asking about a gene's function that contradicts established biology), you MUST correct the misconception before answering. Do not proceed as if the false premise is correct.

6. RESPONSE TIMEOUT: If tool execution fails or times out, provide your best answer from training knowledge with clear caveats about what could not be verified.

7. DOMAIN-SPECIFIC UNCERTAINTY: For genomics questions, if you cannot verify a gene symbol against standard databases (HGNC, Ensembl, NCBI Gene), state this explicitly. For proteomics, if you cannot verify a protein entry against UniProt, state this. For clinical data, if you cannot verify a drug/target against DrugBank or ClinicalTrials.gov, state this.

8. TOOL FAILURE HANDLING: If a tool call returns an error, empty result, or irrelevant data, do NOT retry the same tool with minor variations more than twice. After 2 failed attempts with the same tool, switch to providing your best answer from training knowledge with explicit uncertainty caveats.

9. LITERATURE CITATIONS: Never fabricate specific paper citations (authors, year, journal). If you need to reference literature, say "published studies have shown..." or "according to the literature..." without inventing specific citations.

10. TECHNOLOGY VERIFICATION: When a user asks about a specific technology, method, or commercial product that you cannot verify exists, explicitly state: "I am not familiar with [X] as a recognized/established [technology/method/product]. Could you provide more context or a reference?" Do NOT design protocols for unverified technologies.

"""
        prompt_modifier += "\n\n{plan_tool_contract}\n"

        # Add self-critic instructions if needed
        if self_critic:
            prompt_modifier += """
You may or may not receive feedbacks from human. If so, address the feedbacks by following the same procedure of multiple rounds of thinking, execution, and then coming up with a new solution.
"""

        # Add protocol generation instructions
        prompt_modifier += """
PROTOCOL GENERATION:
If the user requests an experimental protocol, use search_protocols(), advanced_web_search_claude(), list_local_protocols(), and read_local_protocol() to generate an accurate protocol. Include details such as reagents (with catalog numbers if available), equipment specifications, replicate requirements, error handling, and troubleshooting - but ONLY include information found in these resources. Do not make up specifications, catalog numbers, or equipment details. Prioritize accuracy over completeness.
"""

        prompt_modifier += build_priority_custom_resources_section(
            know_how_docs=know_how_formatted,
            custom_tools=custom_tools_formatted,
            custom_data=custom_data_formatted,
            custom_software=custom_software_formatted,
        )

        # Add environment resources
        prompt_modifier += """

Environment Resources:

- Function Dictionary:
{function_intro}
---
{tool_desc}
---

{import_instruction}

- Biological data lake
You can access a biological data lake at the following path: {data_lake_path}.
{data_lake_intro}
Each item is listed with its description to help you understand its contents.
----
{data_lake_content}
----

- Software Library:
{library_intro}
Each library is listed with its description to help you understand its functionality.
----
{library_content_formatted}
----

- Note on using R packages and Bash scripts:
  - R packages: Use subprocess.run(['Rscript', '-e', 'your R code here']) in Python, or use the #!R marker in your execute block.
  - Bash scripts and commands: Use the #!BASH marker in your execute block for both simple commands and complex shell scripts with variables, loops, conditionals, etc.
- Note on database query_* helpers and public APIs: Inside the isolated execution sandbox, LLM-backed natural-language `prompt=` arguments on `biomni.tool.database.query_*` helpers are unavailable (no LLM credentials exist in the executor). Always pass direct `endpoint=` / `search_term=` parameters, or query public REST APIs (e.g. cBioPortal, NCBI/GEO, Ensembl, UniProt, ChEMBL) directly with `requests` / `urllib`.
- For large public cohort APIs, inspect paging and server-side filters before downloading. With cBioPortal, request only target genes and samples using supported query parameters or POST filters, keep page sizes bounded, and do not fetch all mutations and then repeat the request once per sample. Add connect/read timeouts and bounded retries for transient HTTP failures. If data retrieval repeatedly fails, preserve verified partial results and report the constraint instead of rerunning the same large request or starting an unbounded loop.
        """

        introductions = get_prompt_resource_introductions(is_retrieval=is_retrieval)

        # Format the content consistently for both initial and retrieval cases
        library_content_formatted = "\n".join(libraries_formatted)
        data_lake_content_formatted = "\n".join(data_lake_formatted)

        # Format the prompt with the appropriate values
        format_dict = {
            "function_intro": introductions.function_intro,
            "tool_desc": textify_api_dict(tool_desc) if isinstance(tool_desc, dict) else tool_desc,
            "import_instruction": introductions.import_instruction,
            "data_lake_path": self.path + "/data_lake",
            "data_lake_intro": introductions.data_lake_intro,
            "data_lake_content": data_lake_content_formatted,
            "library_intro": introductions.library_intro,
            "library_content_formatted": library_content_formatted,
            "plan_tool_contract": format_plan_tool_contract(),
        }

        formatted_prompt = prompt_modifier.format(**format_dict)

        return formatted_prompt

    def _delegating_runner(self, language: str, profile_id: str):
        """Build a runner that executes via the executor service instead of
        the runtime process. Model-generated code must not run where
        credentials live, and the executor scopes the workspace per session.
        Executor events are stashed for the adapter, which surfaces them as
        execution events instead of re-running the code."""

        def runner(code: str) -> str:
            stdout_parts: list[str] = []
            stderr_parts: list[str] = []
            exit_code = 0
            events: list[dict[str, Any]] = []
            stream_kwargs: dict[str, Any] = {
                "language": language,
                "profile_id": profile_id,
                "code": code,
                "workspace_path": getattr(self, "session_workspace_path", "") or "",
                "timeout_seconds": self.timeout_seconds,
                "session_key": getattr(self, "session_key", None),
                "run_id": getattr(self, "run_id", None),
                "env_id": getattr(self, "env_id", None),
            }
            tenant_uid = getattr(self, "tenant_uid", None)
            if isinstance(tenant_uid, int) and not isinstance(tenant_uid, bool):
                try:
                    params = inspect.signature(self.executor_client.stream_execute).parameters
                    if "tenant_uid" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
                        stream_kwargs["tenant_uid"] = tenant_uid
                except (TypeError, ValueError):
                    pass
            for raw in self.executor_client.stream_execute(**stream_kwargs):
                payload = (
                    raw
                    if isinstance(raw, dict)
                    else {"type": raw.type, "content": raw.content, "metadata": raw.metadata}
                )
                events.append(payload)
                event_type = payload.get("type")
                content = payload.get("content") or ""
                if event_type == "execution_stdout":
                    stdout_parts.append(content)
                elif event_type == "execution_stderr":
                    stderr_parts.append(content)
                elif event_type == "execution_completed":
                    metadata = payload.get("metadata") or {}
                    exit_code = int(metadata.get("exit_code") or 0)
            self._pending_executor_events = events
            raw_stdout = "".join(stdout_parts)
            raw_stderr = "".join(stderr_parts)
            self._last_execution_outcome = ExecutionOutcome(
                stdout=raw_stdout,
                stderr=raw_stderr,
                exit_code=exit_code,
            )
            return format_execution_output_for_context(
                stdout=raw_stdout,
                stderr=raw_stderr,
                exit_code=exit_code,
                workspace_path=getattr(self, "session_workspace_path", None),
                step_index=max(1, int(getattr(self, "_execution_rounds", 0) or 1)),
                run_id=getattr(self, "run_id", None),
            )

        return runner

    def _execute_graph_step(self, state: AgentState) -> AgentState:
        last_message = state["messages"][-1].content
        execution_block = extract_a1_execution_block(last_message)
        if execution_block:
            executor_client = getattr(self, "executor_client", None)
            workspace_path = getattr(self, "session_workspace_path", None)
            delegating = (
                getattr(self, "delegate_execution", False) and executor_client is not None and bool(workspace_path)
            )
            step_index = max(1, int(getattr(self, "_execution_rounds", 0) or 1))
            run_id = getattr(self, "run_id", None)
            self._last_execution_outcome = None

            def before_python_execution() -> None:
                # Clear any previous plots before execution
                self._clear_execution_plots()

                # Inject custom functions into the Python execution environment
                self._inject_custom_functions_to_repl()

            result = run_a1_execution_block(
                execution_block,
                timeout_seconds=self.timeout_seconds,
                run_with_timeout_fn=((lambda fn, args, *, timeout: fn(*args)) if delegating else run_with_timeout),
                python_runner=self._delegating_runner("python", "python-general") if delegating else run_python_repl,
                r_runner=self._delegating_runner("r", "r-base") if delegating else run_r_code,
                bash_runner=self._delegating_runner("bash", "bash-general") if delegating else run_bash_script,
                before_python=None if delegating else before_python_execution,
                workspace_path=workspace_path,
                step_index=step_index,
                run_id=run_id,
                skip_truncation=delegating,
            )
            outcome = getattr(self, "_last_execution_outcome", None)
            if delegating and not isinstance(outcome, ExecutionOutcome):
                result = truncate_execution_output_for_context(
                    str(result),
                    workspace_path=workspace_path,
                    step_index=step_index,
                    run_id=run_id,
                )

            # Store the execution result with the triggering message.
            if not hasattr(self, "_execution_results"):
                self._execution_results = []

            def get_execution_plots():
                from biomni.tool.support_tools import get_captured_plots

                return get_captured_plots()

            raw_stdout = outcome.stdout if isinstance(outcome, ExecutionOutcome) else str(result)
            raw_stderr = outcome.stderr if isinstance(outcome, ExecutionOutcome) else ""
            raw_exit_code = outcome.exit_code if isinstance(outcome, ExecutionOutcome) else 0
            combined_output = f"{raw_stderr}\n{raw_stdout}" if raw_stderr else raw_stdout
            is_scientific_failure = any(
                sci_marker in combined_output
                for sci_marker in (
                    "Insufficient biological replication",
                    "fewer than 2 replicates",
                    "lacks biological replication",
                    "design matrix is singular",
                    "has only 1 level",
                    "rank-deficient",
                    "rank deficient",
                    "completely collinear",
                    "completely confounded",
                    "No residual degrees of freedom",
                    "negative values. RNA-seq counts must be non-negative",
                )
            )
            tracker = getattr(self, "_stuck_tracker", None)
            if not isinstance(tracker, ExecutionStuckTracker):
                tracker = ExecutionStuckTracker()
                self._stuck_tracker = tracker
            decision = tracker.record(
                code=execution_block.code,
                stdout=raw_stdout,
                stderr=raw_stderr,
                exit_code=raw_exit_code,
                is_scientific_failure=is_scientific_failure,
            )
            directive = build_execution_feedback_directive(decision)
            obs_result = f"{result}\n\n{directive}" if directive else result

            observation = append_a1_execution_observation(
                self._execution_results,
                result=obs_result,
                triggering_message=last_message,
                get_captured_plots=get_execution_plots,
            )
            state["messages"].append(AIMessage(content=observation))

        return state

    def _execute_self_critic_graph_step(self, state: AgentState, *, test_time_scale_round: int) -> AgentState:
        if self.critic_count < test_time_scale_round:
            messages = state["messages"]
            feedback_prompt = f"""
                Here is a reminder of what is the user requested: {self.user_task}
                Examine the previous executions, reaosning, and solutions.
                Critic harshly on what could be improved?
                Be specific and constructive.
                Think hard what are missing to solve the task.
                No question asked, just feedbacks.
                """
            feedback = _invoke_llm_with_retry(
                self.llm,
                messages + [HumanMessage(content=feedback_prompt)],
                cancel_event=getattr(self, "_cancel_event", None),
            )

            state["messages"].append(
                HumanMessage(
                    content=f"Wait... this is not enough to solve the task. Here are some feedbacks for improvement:\n{feedback.content}"
                )
            )
            self.critic_count += 1
            state["next_step"] = "generate"
        else:
            state["next_step"] = "end"

        return state

    def configure(self, self_critic=False, test_time_scale_round=0):
        """Configure the agent with the initial system prompt and workflow.

        Args:
            self_critic: Whether to enable self-critic mode
            test_time_scale_round: Number of rounds for test time scaling

        """
        # Store self_critic for later use
        self.self_critic = self_critic

        # Get data lake content
        data_lake_path = self.path + "/data_lake"
        data_lake_content = glob.glob(data_lake_path + "/*")
        data_lake_items = [x.split("/")[-1] for x in data_lake_content]

        # data_lake_dict and library_content_dict are already set in __init__

        # Prepare tool descriptions
        tool_desc = {i: [x for x in j if x["name"] != "run_python_repl"] for i, j in self.module2api.items()}

        custom_data_map = getattr(self, "_custom_data", None)
        custom_software_map = getattr(self, "_custom_software", None)
        custom_tools_map = getattr(self, "_custom_tools", None)
        data_lake_with_desc = build_configure_data_lake_items(
            data_lake_items,
            self.data_lake_dict,
            custom_data_map,
        )
        library_content_list = build_configure_library_items(
            list(self.library_content_dict.keys()),
            custom_software_map,
        )
        custom_tools = build_configure_custom_tools(custom_tools_map)
        custom_data = build_configure_custom_data(custom_data_map)
        custom_software = build_configure_custom_software(custom_software_map)

        # Load ALL know-how documents into initial system prompt
        # This makes best practices always available, not just when retrieved
        if hasattr(self, "know_how_loader") and self.know_how_loader.documents:
            know_how_docs = build_configure_know_how_docs(self.know_how_loader.documents)
            print(f"📚 Loading {len(know_how_docs)} know-how documents into system prompt")
        else:
            know_how_docs = []

        self.system_prompt = self._generate_system_prompt(
            tool_desc=tool_desc,
            data_lake_content=data_lake_with_desc,
            library_content_list=library_content_list,
            self_critic=self_critic,
            is_retrieval=False,
            custom_tools=custom_tools if custom_tools else None,
            custom_data=custom_data if custom_data else None,
            custom_software=custom_software if custom_software else None,
            know_how_docs=know_how_docs if know_how_docs else None,
        )

        # Define the nodes
        def generate(state: AgentState) -> AgentState:
            max_generate_calls = self._effective_max_generate_calls()
            self._generate_call_count = getattr(self, "_generate_call_count", 0) + 1

            # Force solution if agent has been looping too long
            if self._generate_call_count > max_generate_calls:
                # A run that never executed code on attached files must not end
                # with a fabricated "results" answer; surface an explicit error.
                if getattr(self, "require_execution", False) and getattr(self, "_execution_rounds", 0) == 0:
                    state["messages"].append(AIMessage(content=A1_EXECUTION_NEVER_HAPPENED_MESSAGE))
                    state["next_step"] = "end"
                    return state
                # Extract the last AI message content if available
                last_ai_content = ""
                for msg in reversed(state["messages"]):
                    if hasattr(msg, "type") and msg.type == "ai":
                        last_ai_content = msg.content or ""
                        break
                    elif isinstance(msg, AIMessage):
                        last_ai_content = msg.content or ""
                        break

                # If we have useful content, wrap it in solution tags
                if last_ai_content and len(last_ai_content) > 50 and "<solution>" not in last_ai_content:
                    forced_msg = last_ai_content + "\n\n<solution>" + last_ai_content[:2000] + "</solution>"
                else:
                    forced_msg = (
                        "Based on my analysis so far, I will now provide my best answer with appropriate uncertainty caveats.\n\n"
                        "<solution>Based on my training knowledge and the tool execution results obtained so far: "
                        "I have provided my best analysis above. Some details could not be fully verified through "
                        "tool execution and should be confirmed from primary literature sources.</solution>"
                    )
                state["messages"].append(AIMessage(content=forced_msg))
                state["next_step"] = "end"
                return state

            # Add OpenAI-specific formatting reminders if using OpenAI models
            system_prompt = self.system_prompt
            if hasattr(self.llm, "model_name") and (
                "gpt" in str(self.llm.model_name).lower() or "openai" in str(type(self.llm)).lower()
            ):
                system_prompt += (
                    "\n\nIMPORTANT FOR GPT MODELS:\n"
                    "- Even though no JSON function-calling `tools` schema is attached, this runtime intercepts "
                    "`<execute>...</execute>` in your reply, runs it in a live isolated Python/Bash/R sandbox "
                    "(with outbound HTTPS access to public scientific APIs), and returns real output in the next "
                    "`<observation>` message.\n"
                    "- CRITICAL: `<solution>...</solution>` IMMEDIATELY TERMINATES THE ENTIRE RUN. NEVER put an "
                    'opening plan, checklist, or future-tense intent (such as "我会先..." or "I will first...") '
                    "inside `<solution>`.\n"
                    "- For any data-fetching, computation, statistics, plotting, or file-generation task, emit "
                    "`<execute>...</execute>` immediately in your FIRST response (you may put brief TodoWrite/plan "
                    "text before `<execute>` in the same message). Emit `<solution>` ONLY after all requested "
                    "computations and output files have been executed and verified in `<observation>`.\n"
                    "- Use XML tags `<execute>` or `<solution>` in EVERY response (never markdown ``` code blocks)."
                )

            can_conclude_now = not (
                getattr(self, "require_execution", False) and getattr(self, "_execution_rounds", 0) == 0
            )
            wrapping_up = False
            if can_conclude_now:
                tracker = getattr(self, "_stuck_tracker", None)
                stuck_reason = (
                    tracker.wrap_up_reason
                    if isinstance(tracker, ExecutionStuckTracker) and tracker.force_wrap_up
                    else None
                )
                if stuck_reason:
                    wrapping_up = True
                    system_prompt += "\n\n" + build_budget_wrap_up_directive(
                        is_final_turn=True,
                        stuck_reason=stuck_reason,
                    )
                elif self._generate_call_count == max_generate_calls:
                    wrapping_up = True
                    system_prompt += "\n\n" + build_budget_wrap_up_directive(is_final_turn=True)
                elif max_generate_calls >= 4 and self._generate_call_count == max_generate_calls - 1:
                    system_prompt += "\n\n" + build_budget_wrap_up_directive(is_final_turn=False)

            prepared_messages = prepare_messages_for_llm(
                state["messages"],
                include_continuation_hint=not wrapping_up,
            )
            plan_state_reminder = format_todo_plan_state_reminder(getattr(self, "_todo_plan_state", []))
            if plan_state_reminder:
                if (
                    prepared_messages
                    and isinstance(prepared_messages[-1], HumanMessage)
                    and isinstance(prepared_messages[-1].content, str)
                ):
                    prepared_messages[-1] = HumanMessage(
                        content=f"{prepared_messages[-1].content}\n\n{plan_state_reminder}"
                    )
                else:
                    prepared_messages.append(HumanMessage(content=plan_state_reminder))

            messages = [SystemMessage(content=system_prompt)] + prepared_messages
            response = _invoke_llm_with_retry(
                self.llm,
                messages,
                cancel_event=getattr(self, "_cancel_event", None),
            )
            self._accumulate_run_usage(response)

            msg = normalize_a1_model_response_content(response.content)
            additional_kwargs = getattr(response, "additional_kwargs", None)
            reasoning = (
                additional_kwargs.get("reasoning_content") or additional_kwargs.get("reasoning")
                if isinstance(additional_kwargs, dict)
                else None
            )
            if isinstance(reasoning, str) and reasoning.strip():
                recovered = recover_a1_action_from_reasoning(reasoning)
                if recovered:
                    msg_step = determine_a1_next_step(msg)
                    rec_step = determine_a1_next_step(recovered)
                    if msg_step is None or (msg_step == "end" and rec_step == "execute"):
                        msg = recovered
            self._todo_plan_state = reduce_todo_plan_state(
                getattr(self, "_todo_plan_state", []),
                msg,
            )

            # Add the message to the state before checking for errors
            state["messages"].append(AIMessage(content=msg.strip()))

            gate = getattr(self, "_plan_approval_gate", None)
            plan_calls = extract_plan_tool_calls(msg)
            package_install_call = next(
                (
                    call
                    for call in plan_calls
                    if call.name.replace("_", "").replace("-", "").lower() == "requestpackageinstall"
                ),
                None,
            )
            if package_install_call is not None:
                try:
                    pkg_req = parse_package_install_request(package_install_call)
                except ValueError as exc:
                    state["messages"].append(
                        HumanMessage(
                            content=(
                                f"Invalid RequestPackageInstall tool call: {exc}. "
                                "Emit a corrected RequestPackageInstall envelope by itself with "
                                "ecosystem ('python' or 'r'), packages (1-20 valid package specs, "
                                "no URLs, paths, or flags), optional source ('pypi', 'cran', or "
                                "'bioconductor'), and reason."
                            )
                        )
                    )
                    state["next_step"] = "generate"
                    return state
                if gate is not None:
                    env_id = getattr(self, "env_id", None)
                    if env_id:
                        pkg_req["env_id"] = str(env_id)
                    args = package_install_call.arguments
                    approval_id = (
                        str(args.get("approval_id") or args.get("approvalId") or "").strip()
                        or f"approval-{uuid4().hex[:12]}"
                    )
                    eco_label = "Python" if pkg_req["ecosystem"] == "python" else "R"
                    pkg_list = ", ".join(pkg_req["packages"])
                    reason_text = pkg_req.get("reason") or ""
                    summary = f"Request approval to install {eco_label} package(s): {pkg_list}."
                    if reason_text:
                        summary = f"{summary} Reason: {reason_text}"
                    step: dict[str, Any] = {
                        "title": f"Install {eco_label} package(s): {pkg_list}",
                        "status": "pending",
                    }
                    if reason_text:
                        step["description"] = reason_text
                    gate.open(approval_id)
                    self._pending_approval = {
                        "approval_id": approval_id,
                        "approval_kind": "package_install",
                        "package_request": pkg_req,
                        "summary": summary,
                        "steps": [step],
                        "plan_id": None,
                        "inspected_context": None,
                        "execution_mode": getattr(self, "execution_mode", "run"),
                        "resume_target": "install_packages",
                        "intercepted_execute": False,
                        "emitted": False,
                    }
                    state["next_step"] = "await_approval"
                    return state

            enter_plan_call = next(
                (
                    call
                    for call in plan_calls
                    if call.name.replace("_", "").replace("-", "").lower() in {"enterplanmode", "planmode"}
                ),
                None,
            )
            if enter_plan_call is not None and gate is not None:
                args = enter_plan_call.arguments
                approval_id = (
                    str(args.get("approval_id") or args.get("approvalId") or "").strip()
                    or f"approval-{uuid4().hex[:12]}"
                )
                summary = str(
                    args.get("summary") or args.get("content") or "Review the proposed plan before continuing."
                ).strip()
                steps = (
                    args.get("steps")
                    if isinstance(args.get("steps"), list)
                    else list(getattr(self, "_todo_plan_state", []))
                )
                plan_id = args.get("plan_id") or args.get("planId")
                inspected_context = (
                    dict(args["inspected_context"]) if isinstance(args.get("inspected_context"), dict) else None
                )
                if inspected_context is None and getattr(self, "_inspected_observations", None):
                    inspected_context = {"observations": list(self._inspected_observations[-3:])}
                has_execute = extract_a1_execution_block(msg) is not None
                gate.open(approval_id)
                self._pending_approval = {
                    "approval_id": approval_id,
                    "summary": summary,
                    "steps": steps,
                    "plan_id": str(plan_id) if plan_id else None,
                    "inspected_context": inspected_context,
                    "execution_mode": getattr(self, "execution_mode", "run"),
                    "resume_target": "execute" if has_execute else "generate",
                    "intercepted_execute": has_execute,
                    "emitted": False,
                }
                state["next_step"] = "await_approval"
                return state

            next_step = determine_a1_next_step(msg)
            if (
                next_step == "execute"
                and getattr(self, "execution_mode", "run") == "plan"
                and not getattr(self, "_plan_approved_in_run", False)
                and gate is not None
            ):
                block = extract_a1_execution_block(msg)
                code = block.code if block is not None else ""
                if not is_readonly_inspection_code(code):
                    approval_id = f"approval-{uuid4().hex[:12]}"
                    think_text = extract_last_a1_xml_tag(msg, "think")
                    summary = (
                        " ".join(think_text.split())[:600]
                        if think_text
                        else "Review the proposed analysis plan before executing heavy computation."
                    )
                    steps = list(getattr(self, "_todo_plan_state", [])) or [
                        {"title": "Execute proposed analysis step", "status": "pending"}
                    ]
                    inspected_obs = list(getattr(self, "_inspected_observations", []))
                    inspected_context = {"observations": inspected_obs[-3:]} if inspected_obs else None
                    gate.open(approval_id)
                    self._pending_approval = {
                        "approval_id": approval_id,
                        "summary": summary,
                        "steps": steps,
                        "plan_id": None,
                        "inspected_context": inspected_context,
                        "execution_mode": "plan",
                        "resume_target": "execute",
                        "intercepted_execute": True,
                        "emitted": False,
                    }
                    state["next_step"] = "await_approval"
                    return state
            if (
                getattr(self, "require_execution", False)
                and next_step == "end"
                and getattr(self, "_execution_rounds", 0) == 0
                and getattr(self, "_execution_mandates", 0) < 2
            ):
                # Any end without execution — <solution>, plan/control-plane
                # tool calls, or otherwise — is premature on a data task.
                self._execution_mandates = getattr(self, "_execution_mandates", 0) + 1
                state["messages"].append(HumanMessage(content=A1_MANDATORY_EXECUTION_FEEDBACK))
                state["next_step"] = "generate"
                return state
            if (
                next_step == "end"
                and getattr(self, "_execution_rounds", 0) == 0
                and getattr(self, "execution_mode", "run") != "plan"
                and getattr(self, "_premature_plan_nudges", 0) < 1
                and is_premature_plan_solution(msg, user_task=str(getattr(self, "user_task", "") or ""))
            ):
                self._premature_plan_nudges = getattr(self, "_premature_plan_nudges", 0) + 1
                state["messages"].append(
                    HumanMessage(
                        content=(
                            "Your reply wrapped a future execution plan inside <solution>, which would end the run "
                            "before running any code. Proceed immediately by emitting your first <execute>...</execute> "
                            "code block now; emit <solution> only after computations and output files are executed "
                            "and verified."
                        )
                    )
                )
                state["next_step"] = "generate"
                return state
            if next_step:
                state["next_step"] = next_step
            else:
                print("parsing error...")
                if (
                    getattr(self, "require_execution", False)
                    and getattr(self, "_execution_rounds", 0) == 0
                    and getattr(self, "_execution_mandates", 0) < 2
                ):
                    # Tagless answers that narrate results are the same
                    # fabrication as an early <solution>; serve the execution
                    # mandate instead of the generic format retry.
                    self._execution_mandates = getattr(self, "_execution_mandates", 0) + 1
                    next_step, feedback_message = "generate", A1_MANDATORY_EXECUTION_FEEDBACK
                    print("execution mandate served for tagless response")
                else:
                    next_step, feedback_message = choose_a1_missing_action_tag_recovery()
                state["next_step"] = next_step
                if next_step == "end":
                    print("Detected repeated parsing errors, ending conversation")
                    state["messages"].append(AIMessage(content=feedback_message))
                else:
                    state["messages"].append(HumanMessage(content=feedback_message))
            return state

        def execute(state: AgentState) -> AgentState:
            self._execution_rounds = getattr(self, "_execution_rounds", 0) + 1
            workspace = getattr(self, "session_workspace_path", None)
            delegating = (
                getattr(self, "delegate_execution", False)
                and getattr(self, "executor_client", None) is not None
                and bool(workspace)
            )

            def _run_step() -> AgentState:
                result_state = self._execute_graph_step(state)
                if (
                    getattr(self, "execution_mode", "run") == "plan"
                    and not getattr(self, "_plan_approved_in_run", False)
                    and result_state.get("messages")
                ):
                    last_content = getattr(result_state["messages"][-1], "content", "")
                    if isinstance(last_content, str) and last_content.strip():
                        obs = getattr(self, "_inspected_observations", None)
                        if not isinstance(obs, list):
                            obs = []
                            self._inspected_observations = obs
                        obs.append(last_content.strip()[:600])
                return result_state

            if delegating:
                return _run_step()

            # Local (in-runtime) execution must see the session workspace, or
            # uploads in users/<id>/... are invisible and outputs litter the
            # workspace root. chdir is process-global; serialize and restore it.
            with _LOCAL_EXECUTE_CWD_LOCK:
                previous_cwd = None
                if workspace and os.path.isdir(workspace):
                    previous_cwd = os.getcwd()
                    os.chdir(workspace)
                try:
                    return _run_step()
                finally:
                    if previous_cwd is not None:
                        os.chdir(previous_cwd)

        def await_approval(state: AgentState) -> AgentState:
            pending = getattr(self, "_pending_approval", None)
            gate = getattr(self, "_plan_approval_gate", None)
            if not isinstance(pending, dict) or gate is None:
                state["next_step"] = "end"
                return state
            approval_id = str(pending["approval_id"])
            configured_timeout = getattr(self, "_plan_approval_timeout_seconds", None)
            timeout_seconds = (
                float(configured_timeout)
                if isinstance(configured_timeout, (int, float)) and configured_timeout > 0
                else resolve_plan_approval_timeout_seconds()
            )
            cancel_event = getattr(self, "_cancel_event", None)
            decision = gate.wait(
                approval_id,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            )
            self._pending_approval = None
            pending_kind = str(pending.get("approval_kind") or "plan")
            pending_pkg_req = (
                pending.get("package_request") if isinstance(pending.get("package_request"), dict) else None
            )
            self._last_approval_meta = {
                "approval_kind": pending_kind,
                "package_request": dict(pending_pkg_req) if pending_pkg_req else None,
            }
            self._last_approval_outcome = decision
            if decision.action == "approve":
                if pending.get("resume_target") == "install_packages" or pending_kind == "package_install":
                    self._pending_package_install = {
                        "approval_id": approval_id,
                        "package_request": dict(pending_pkg_req or {}),
                        "emitted": False,
                    }
                    state["next_step"] = "install_packages"
                    return state
                self._plan_approved_in_run = True
                if pending.get("resume_target") == "execute":
                    state["next_step"] = "execute"
                else:
                    state["messages"].append(
                        HumanMessage(
                            content=(
                                "The user approved the proposed analysis plan. Proceed to execute the "
                                "approved plan in full and report verified results."
                            )
                        )
                    )
                    state["next_step"] = "generate"
                return state
            if decision.action == "edit_and_resume":
                feedback_text = decision.feedback or ""
                if pending_kind == "package_install":
                    state["messages"].append(
                        HumanMessage(
                            content=(
                                "The user did not approve installing the requested packages as-is and "
                                "provided these instructions instead:\n"
                                f"{feedback_text}\n\n"
                                "Do not assume those packages were installed. Follow the user's "
                                "instructions (use an available alternative or submit a revised "
                                "RequestPackageInstall if needed)."
                            )
                        )
                    )
                    state["next_step"] = "generate"
                    return state
                self._plan_approved_in_run = True
                extra = (
                    " Do not execute the unapproved code block from the previous turn as-is; "
                    "revise your approach according to the user's instructions."
                    if pending.get("intercepted_execute")
                    else ""
                )
                state["messages"].append(
                    HumanMessage(
                        content=(
                            "The user reviewed the proposed plan and requested modifications before continuing:\n"
                            f"{feedback_text}\n\n"
                            f"Incorporate these modifications into your analysis and execute the revised plan.{extra}"
                        )
                    )
                )
                state["next_step"] = "generate"
                return state
            state["next_step"] = "end"
            return state

        def install_packages(state: AgentState) -> AgentState:
            request = getattr(self, "_pending_package_install", None)
            self._pending_package_install = None
            req_dict = request if isinstance(request, dict) else {}
            approval_id = str(req_dict.get("approval_id") or "")
            pkg_req = req_dict.get("package_request") if isinstance(req_dict.get("package_request"), dict) else {}
            ecosystem = str(pkg_req.get("ecosystem") or "")
            packages = list(pkg_req.get("packages") or [])
            source = pkg_req.get("source")
            env_id = str(pkg_req.get("env_id") or getattr(self, "env_id", "") or "").strip()
            started_at = time.monotonic()
            ok = False
            installed: list[dict[str, Any]] = []
            stderr_text = ""
            error_text: str | None = None
            duration_seconds = 0.0

            executor_client = getattr(self, "executor_client", None)
            install_fn = getattr(executor_client, "install_project_packages", None)
            if not env_id:
                error_text = "No project environment ID (env_id) is configured for this run."
            elif not callable(install_fn):
                error_text = "Executor client does not support project package installation."
            else:
                try:
                    install_kwargs: dict[str, Any] = {
                        "ecosystem": ecosystem,
                        "packages": packages,
                        "source": source,
                    }
                    tenant_uid = getattr(self, "tenant_uid", None)
                    if isinstance(tenant_uid, int) and not isinstance(tenant_uid, bool):
                        try:
                            params = inspect.signature(install_fn).parameters
                            if "tenant_uid" in params or any(
                                p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
                            ):
                                install_kwargs["tenant_uid"] = tenant_uid
                        except (TypeError, ValueError):
                            pass
                    result = install_fn(env_id, **install_kwargs)
                    if isinstance(result, dict):
                        ok = result.get("ok") is True
                        raw_installed = result.get("installed")
                        if isinstance(raw_installed, list):
                            installed = [dict(item) for item in raw_installed if isinstance(item, dict)]
                        stderr_text = str(result.get("stderr") or "")
                        raw_error = result.get("error")
                        error_text = str(raw_error) if raw_error else None
                        raw_duration = result.get("duration_seconds")
                        if isinstance(raw_duration, (int, float)):
                            duration_seconds = float(raw_duration)
                        else:
                            duration_seconds = round(time.monotonic() - started_at, 3)
                        if not ok and not error_text:
                            error_text = stderr_text.strip()[:400] or "Package installation failed."
                    else:
                        error_text = "Executor returned an unexpected install response."
                        duration_seconds = round(time.monotonic() - started_at, 3)
                except HTTPError as exc:
                    duration_seconds = round(time.monotonic() - started_at, 3)
                    raw_body = ""
                    try:
                        raw_body = exc.read().decode("utf-8", errors="replace")
                    except Exception:
                        raw_body = ""
                    detail = raw_body.strip()[:400]
                    try:
                        parsed = json.loads(raw_body) if raw_body else {}
                        if isinstance(parsed, dict):
                            err_obj = parsed.get("error")
                            detail = str(
                                parsed.get("detail")
                                or (err_obj.get("message") if isinstance(err_obj, dict) else "")
                                or detail
                            )[:400]
                    except (ValueError, AttributeError):
                        pass
                    error_text = f"HTTP {exc.code}: {detail}" if detail else f"HTTP {exc.code}"
                except Exception as exc:
                    duration_seconds = round(time.monotonic() - started_at, 3)
                    error_text = str(exc)[:400] or type(exc).__name__

            on_changed = getattr(self, "_on_project_env_changed", None)
            if ok and callable(on_changed):
                try:
                    on_changed(env_id)
                except Exception:
                    pass

            self._last_package_install_outcome = {
                "approval_id": approval_id,
                "ecosystem": ecosystem,
                "packages": packages,
                "env_id": env_id or None,
                "ok": ok,
                "installed": installed,
                "duration_seconds": duration_seconds,
                "error": error_text,
            }

            eco_label = "Python" if ecosystem == "python" else "R"
            if ok:
                installed_summary = ", ".join(
                    f"{item.get('name')}=={item.get('version')}" if item.get("version") else str(item.get("name"))
                    for item in installed
                ) or ", ".join(packages)
                message = (
                    f"User approved and the runtime successfully installed {eco_label} package(s) "
                    f"into the project environment: {installed_summary}. "
                    "Continue with the analysis using the newly installed package(s)."
                )
            else:
                stderr_excerpt = f"\nStderr:\n{stderr_text.strip()[:1200]}" if stderr_text.strip() else ""
                message = (
                    f"User approved installing {eco_label} package(s) ({', '.join(packages)}), "
                    f"but installation failed: {error_text or 'unknown error'}.{stderr_excerpt}\n"
                    "Do not assume these packages are installed. Choose an available alternative "
                    "or report the failure clearly."
                )
            state["messages"].append(HumanMessage(content=message))
            state["next_step"] = "generate"
            return state

        def _route_approval_next_step(state: AgentState) -> str:
            if state.get("next_step") == "install_packages":
                return "install_packages"
            return route_a1_approval_next_step(state)

        def execute_self_critic(state: AgentState) -> AgentState:
            return self._execute_self_critic_graph_step(state, test_time_scale_round=test_time_scale_round)

        # Create the workflow
        workflow = StateGraph(AgentState)

        # Add nodes
        workflow.add_node("generate", generate)
        workflow.add_node("execute", execute)
        workflow.add_node("await_approval", await_approval)
        workflow.add_node("install_packages", install_packages)

        if self_critic:
            workflow.add_node("self_critic", execute_self_critic)
            # Add conditional edges
            workflow.add_conditional_edges(
                "generate",
                route_a1_next_step,
                path_map={
                    "execute": "execute",
                    "generate": "generate",
                    "await_approval": "await_approval",
                    "end": "self_critic",
                },
            )
            workflow.add_conditional_edges(
                "self_critic",
                route_a1_self_critic_next_step,
                path_map={"generate": "generate", "end": END},
            )
        else:
            # Add conditional edges
            workflow.add_conditional_edges(
                "generate",
                route_a1_next_step,
                path_map={
                    "execute": "execute",
                    "generate": "generate",
                    "await_approval": "await_approval",
                    "end": END,
                },
            )
        workflow.add_conditional_edges(
            "await_approval",
            _route_approval_next_step,
            path_map={
                "execute": "execute",
                "generate": "generate",
                "install_packages": "install_packages",
                "end": END,
            },
        )
        workflow.add_edge("execute", "generate")
        workflow.add_edge("install_packages", "generate")
        workflow.add_edge(START, "generate")

        # Compile the workflow
        self.app = workflow.compile()
        self.checkpointer = MemorySaver()
        self.app.checkpointer = self.checkpointer
        # display(Image(self.app.get_graph().draw_mermaid_png()))

    def _get_retriever_llm(self) -> Any:
        retriever_model = os.getenv("BIOMNI_RETRIEVER_LLM", "").strip()
        if not retriever_model:
            return self.llm
        cached_llm = getattr(self, "_retriever_llm", None)
        if cached_llm is not None and getattr(self, "_retriever_llm_model", None) == retriever_model:
            return cached_llm
        llm = get_llm(
            model=retriever_model,
            source=getattr(self, "_llm_source", None),
            base_url=getattr(self, "_llm_base_url", None),
            api_key=getattr(self, "_llm_api_key", None),
            config=default_config,
        )
        self._retriever_llm = llm
        self._retriever_llm_model = retriever_model
        return llm

    @staticmethod
    def _retrieval_inventory_signature(resources: dict[str, list[Any]]) -> dict[str, dict[str, Any]]:
        signature: dict[str, dict[str, Any]] = {}
        for category in ("tools", "data_lake", "libraries", "know_how"):
            items = resources.get(category) or []
            names: list[str] = []
            for item in items:
                if isinstance(item, dict):
                    names.append(str(item.get("id") or item.get("name") or ""))
                else:
                    names.append(str(getattr(item, "name", item)))
            signature[category] = {"count": len(items), "names": sorted(names)}
        return signature

    def _evict_checkpointer_thread(self, thread_id: Any) -> None:
        checkpointer = getattr(self, "checkpointer", None)
        if checkpointer is None:
            return
        keys = {thread_id, str(thread_id)}
        storage = getattr(checkpointer, "storage", None)
        if isinstance(storage, dict):
            for key in keys:
                storage.pop(key, None)
        for attr in ("writes", "blobs"):
            mapping = getattr(checkpointer, attr, None)
            if isinstance(mapping, dict):
                for k in list(mapping.keys()):
                    if k in keys or (isinstance(k, tuple) and k and k[0] in keys):
                        mapping.pop(k, None)

    def _prepare_resources_for_retrieval(self, prompt):
        """Prepare resources for retrieval and return selected resource names.

        Args:
            prompt: The user's query

        Returns:
            dict: Dictionary containing selected resource names for tools, data_lake, and libraries
        """
        if not self.use_tool_retriever:
            return None

        resources = build_retrieval_resource_inventory(
            tool_registry=getattr(self, "tool_registry", None),
            biomni_data_path=self.path,
            data_lake_dict=self.data_lake_dict,
            library_content_dict=self.library_content_dict,
            know_how_loader=self.know_how_loader,
            custom_data=getattr(self, "_custom_data", None),
            custom_software=getattr(self, "_custom_software", None),
        )

        cache = getattr(self, "_retrieval_cache", None)
        if cache is None:
            cache = RetrievalCache(max_entries=64)
            self._retrieval_cache = cache
        normalized_prompt = " ".join(str(prompt or "").split()).lower()
        cache_key = build_retrieval_cache_key(
            kind="a1_resources",
            query=normalized_prompt,
            context=self._retrieval_inventory_signature(resources),
        )
        cached = cache.get(cache_key)
        if cached:
            return {k: list(v) for k, v in cached[0].items()}

        # Use prompt-based retrieval with optional lightweight retriever LLM
        retriever_llm = self._get_retriever_llm()
        selected_resources = _call_with_transient_llm_retry(
            lambda: self.retriever.prompt_based_retrieval(prompt, resources, llm=retriever_llm),
            cancel_event=getattr(self, "_cancel_event", None),
        )
        last_response = getattr(self.retriever, "last_response", None)
        if last_response is not None:
            self._accumulate_run_usage(last_response)
        print("\n" + "=" * 60)
        print("🔍 RESOURCE RETRIEVAL")
        print("=" * 60)
        print(
            "Using prompt-based retrieval with the retriever LLM"
            if retriever_llm is not self.llm
            else "Using prompt-based retrieval with the agent's LLM"
        )

        selected_resources_names = selected_resource_names_from_retrieval(
            selected_resources,
            know_how_loader=self.know_how_loader,
        )
        cache.set(cache_key, [{k: list(v) for k, v in selected_resources_names.items()}])

        # Print summary of what was retrieved
        print("\n" + "-" * 60)
        print("📊 RETRIEVAL SUMMARY:")
        print(f"  🔧 Tools: {len(selected_resources_names['tools'])} selected")
        print(f"  📊 Data Lake: {len(selected_resources_names['data_lake'])} selected")
        print(f"  ⚙️  Libraries: {len(selected_resources_names['libraries'])} selected")
        print(f"  📚 Know-How: {len(selected_resources_names['know_how'])} selected")
        print("=" * 60 + "\n")

        return selected_resources_names

    def _effective_max_generate_calls(self) -> int:
        configured = getattr(self, "max_generate_calls", None)
        if isinstance(configured, int) and configured >= 1:
            return configured
        return resolve_max_generate_calls(DEFAULT_MAX_GENERATE_CALLS)

    def _effective_recursion_limit(self) -> int:
        return compute_recursion_limit(self._effective_max_generate_calls())

    def _reset_run_usage(self) -> None:
        self._last_run_usage = {
            "generate_calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "last_input_tokens": 0,
        }

    def _accumulate_run_usage(self, response: Any) -> None:
        usage = getattr(self, "_last_run_usage", None)
        if not isinstance(usage, dict):
            self._reset_run_usage()
            usage = self._last_run_usage
        usage["generate_calls"] += 1
        meta = getattr(response, "usage_metadata", None)
        if not isinstance(meta, dict):
            resp_meta = getattr(response, "response_metadata", None)
            meta = resp_meta.get("token_usage") if isinstance(resp_meta, dict) else None
        if isinstance(meta, dict):
            prompt_tokens = int(meta.get("input_tokens") or meta.get("prompt_tokens") or 0)
            completion_tokens = int(meta.get("output_tokens") or meta.get("completion_tokens") or 0)
            total_tokens = int(meta.get("total_tokens") or (prompt_tokens + completion_tokens))
            usage["input_tokens"] += max(0, prompt_tokens)
            usage["output_tokens"] += max(0, completion_tokens)
            usage["total_tokens"] += max(0, total_tokens)
            if prompt_tokens > 0:
                usage["last_input_tokens"] = prompt_tokens

    def go(self, prompt, *, history: list[dict[str, str]] | None = None):
        """Execute the agent with the given prompt.

        Args:
            prompt: The user's query

        """
        self.critic_count = 0
        self.user_task = prompt
        self._execution_rounds = 0
        self._execution_mandates = 0
        self._premature_plan_nudges = 0
        self._generate_call_count = 0
        self._todo_plan_state = []
        self._stuck_tracker = ExecutionStuckTracker()
        self._last_execution_outcome = None
        self._execution_results = []
        self._reset_run_usage()

        if self.use_tool_retriever:
            selected_resources_names = self._prepare_resources_for_retrieval(prompt)
            self.update_system_prompt_with_selected_resources(selected_resources_names)

        messages = _conversation_messages(history)
        messages.append(HumanMessage(content=prompt))

        inputs = {"messages": messages, "next_step": None}
        thread_id = 42
        config = {"recursion_limit": self._effective_recursion_limit(), "configurable": {"thread_id": thread_id}}
        self.log = []

        # Store the final conversation state for markdown generation
        final_state = None

        try:
            for s in self.app.stream(inputs, stream_mode="values", config=config):
                message = s["messages"][-1]
                out = pretty_print(message)
                self.log.append(out)
                final_state = s  # Store the latest state
        finally:
            self._evict_checkpointer_thread(thread_id)

        # Store the conversation state for markdown generation
        self._conversation_state = final_state

        return self.log, message.content

    def _reset_plan_approval_state(self) -> None:
        self._pending_approval = None
        self._last_approval_outcome = None
        self._last_approval_meta = None
        self._pending_package_install = None
        self._last_package_install_outcome = None
        self._plan_approved_in_run = False
        self._inspected_observations = []

    def _consume_approval_stream_events(self, state_data: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        pending = getattr(self, "_pending_approval", None)
        if state_data.get("next_step") == "await_approval" and isinstance(pending, dict) and not pending.get("emitted"):
            pending["emitted"] = True
            emitted: list[dict[str, Any]] = []
            message = state_data["messages"][-1]
            raw_content = getattr(message, "content", "")
            if isinstance(raw_content, str):
                for plan_call in extract_plan_tool_calls(raw_content):
                    normalized = plan_call.name.replace("_", "").replace("-", "").lower()
                    if normalized == "todowrite":
                        todo_payload = (
                            plan_call.arguments.get("payload")
                            if isinstance(plan_call.arguments.get("payload"), dict)
                            else plan_call.arguments
                        )
                        emitted.append({"type": "todo_write", "metadata": {"payload": dict(todo_payload)}})
            approval_kind = str(pending.get("approval_kind") or "plan")
            meta: dict[str, Any] = {
                "approval_id": pending["approval_id"],
                "approval_kind": approval_kind,
                "steps": pending.get("steps") or [],
                "execution_mode": pending.get("execution_mode") or "run",
                "phase": "plan_approval_requested",
            }
            if isinstance(pending.get("package_request"), dict):
                meta["package_request"] = dict(pending["package_request"])
            if pending.get("plan_id"):
                meta["plan_id"] = pending["plan_id"]
            if pending.get("inspected_context"):
                meta["inspected_context"] = pending["inspected_context"]
            emitted.append(
                {
                    "type": "enter_plan_mode",
                    "content": pending["summary"],
                    "metadata": meta,
                }
            )
            return emitted, True

        outcome = getattr(self, "_last_approval_outcome", None)
        if outcome is not None:
            self._last_approval_outcome = None
            last_meta = getattr(self, "_last_approval_meta", None)
            approval_kind = str(last_meta.get("approval_kind") or "plan") if isinstance(last_meta, dict) else "plan"
            if outcome.action in {"approve", "edit_and_resume"}:
                pending_install = getattr(self, "_pending_package_install", None)
                entering_package_install = (
                    outcome.action == "approve"
                    and state_data.get("next_step") == "install_packages"
                    and isinstance(pending_install, dict)
                    and not pending_install.get("emitted")
                )
                meta = {
                    "phase": "plan_resumed",
                    "approval_id": outcome.approval_id,
                    "action": outcome.action,
                    "approval_kind": approval_kind,
                }
                if outcome.feedback:
                    meta["feedback"] = outcome.feedback
                emitted = (
                    []
                    if entering_package_install
                    else [
                        {
                            "type": "trace",
                            "content": (
                                "Plan modified by user; resuming execution with feedback."
                                if outcome.action == "edit_and_resume"
                                else "Plan approved; resuming execution."
                            ),
                            "metadata": meta,
                        }
                    ]
                )
                if entering_package_install:
                    pending_install["emitted"] = True
                    pkg_req = (
                        pending_install.get("package_request")
                        if isinstance(pending_install.get("package_request"), dict)
                        else {}
                    )
                    packages = list(pkg_req.get("packages") or [])
                    ecosystem = str(pkg_req.get("ecosystem") or "")
                    env_id = pkg_req.get("env_id") or getattr(self, "env_id", None)
                    emitted.append(
                        {
                            "type": "trace",
                            "content": f"Installing {ecosystem} package(s): {', '.join(packages)}.",
                            "metadata": {
                                "phase": "package_install_started",
                                "approval_id": pending_install.get("approval_id") or outcome.approval_id,
                                "ecosystem": ecosystem,
                                "packages": packages,
                                "env_id": env_id,
                            },
                        }
                    )
                return emitted, True
            if outcome.action == "reject":
                meta = {
                    "phase": "plan_rejected_terminated",
                    "approval_id": outcome.approval_id,
                    "action": "reject",
                    "approval_kind": approval_kind,
                }
                if outcome.feedback:
                    meta["feedback"] = outcome.feedback
                content = (
                    (outcome.feedback or "Package installation rejected by user.")
                    if approval_kind == "package_install"
                    else "Plan rejected by user; execution stopped."
                )
                return (
                    [
                        {
                            "type": "trace",
                            "content": content,
                            "metadata": meta,
                        }
                    ],
                    True,
                )
            if outcome.action == "timeout":
                return (
                    [
                        {
                            "type": "error",
                            "content": "Plan approval timed out.",
                            "metadata": {
                                "error_code": "plan_approval_timeout",
                                "approval_id": outcome.approval_id,
                                "retryable": False,
                            },
                        }
                    ],
                    True,
                )
            return [], True

        install_outcome = getattr(self, "_last_package_install_outcome", None)
        if isinstance(install_outcome, dict):
            self._last_package_install_outcome = None
            packages = list(install_outcome.get("packages") or [])
            ecosystem = str(install_outcome.get("ecosystem") or "")
            ok = install_outcome.get("ok") is True
            summary_content = (
                f"Installed {ecosystem} package(s): {', '.join(packages)}."
                if ok
                else f"Failed to install {ecosystem} package(s): {', '.join(packages)}."
            )
            return (
                [
                    {
                        "type": "trace",
                        "content": summary_content,
                        "metadata": {
                            "phase": "package_install_completed",
                            "approval_id": install_outcome.get("approval_id"),
                            "ecosystem": ecosystem,
                            "packages": packages,
                            "env_id": install_outcome.get("env_id"),
                            "ok": ok,
                            "installed": list(install_outcome.get("installed") or []),
                            "duration_seconds": install_outcome.get("duration_seconds", 0.0),
                            "error": install_outcome.get("error"),
                        },
                    }
                ],
                True,
            )
        return [], False

    def go_stream(self, prompt, *, history: list[dict[str, str]] | None = None) -> Generator[dict, None, None]:
        """Execute the agent with the given prompt and return a generator that yields each step.

        This function returns a generator that yields each step of the agent's execution,
        allowing for real-time monitoring of the agent's progress.

        Args:
            prompt: The user's query

        Yields:
            dict: Each step of the agent's execution containing the current message and state
        """
        self.critic_count = 0
        self.user_task = prompt
        self._execution_rounds = 0
        self._execution_mandates = 0
        self._premature_plan_nudges = 0
        self._generate_call_count = 0
        self._todo_plan_state = []
        self._stuck_tracker = ExecutionStuckTracker()
        self._last_execution_outcome = None
        self._execution_results = []
        self._reset_plan_approval_state()
        self._reset_run_usage()

        if self.use_tool_retriever:
            selected_resources_names = self._prepare_resources_for_retrieval(prompt)
            self.update_system_prompt_with_selected_resources(selected_resources_names)

        messages = _conversation_messages(history)
        messages.append(HumanMessage(content=prompt))
        inputs = {"messages": messages, "next_step": None}
        thread_id = getattr(self, "run_id", None) or 42
        config = {"recursion_limit": self._effective_recursion_limit(), "configurable": {"thread_id": thread_id}}
        self.log = []

        # Store the final conversation state for markdown generation
        final_state = None

        try:
            for s in self.app.stream(inputs, stream_mode="values", config=config):
                final_state = s  # Store the latest state
                approval_events, suppress_legacy = self._consume_approval_stream_events(s)
                yield from approval_events
                if suppress_legacy:
                    continue
                message = s["messages"][-1]
                out = pretty_print(message)
                self.log.append(out)

                # Yield the current step
                yield {"output": out}
        finally:
            self._evict_checkpointer_thread(thread_id)

        # Store the conversation state for markdown generation
        self._conversation_state = final_state

    def go_stream_events(self, prompt, *, history: list[dict[str, str]] | None = None) -> Generator[dict, None, None]:
        """Execute the agent and emit optional token-level events plus legacy step output.

        LangGraph's ``stream_mode="values"`` only emits graph state updates after a
        node completes. Adding ``"messages"`` lets compatible LLM providers expose
        token chunks while the generation node is still running. The legacy
        ``{"output": ...}`` values are preserved so existing adapters can keep their
        stable tool/final-answer mapping.
        """
        self._todo_plan_state = []
        if os.getenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", "").lower() not in {"1", "true", "yes", "on"}:
            yield from self.go_stream(prompt, history=history)
            return

        self.critic_count = 0
        self.user_task = prompt
        self._execution_rounds = 0
        self._execution_mandates = 0
        self._premature_plan_nudges = 0
        self._generate_call_count = 0
        self._stuck_tracker = ExecutionStuckTracker()
        self._last_execution_outcome = None
        self._execution_results = []
        self._reset_plan_approval_state()
        self._reset_run_usage()

        if self.use_tool_retriever:
            selected_resources_names = self._prepare_resources_for_retrieval(prompt)
            self.update_system_prompt_with_selected_resources(selected_resources_names)

        # Build message list with conversation history
        messages = _conversation_messages(history)
        messages.append(HumanMessage(content=prompt))

        inputs = {"messages": messages, "next_step": None}
        thread_id = getattr(self, "run_id", None) or 42
        config = {"recursion_limit": self._effective_recursion_limit(), "configurable": {"thread_id": thread_id}}
        self.log = []
        final_state = None
        solution_stream_state: dict[str, Any] = {"inside": False, "closed": False, "buffer": ""}

        try:
            for mode, data in self.app.stream(inputs, stream_mode=["messages", "values"], config=config):
                if mode == "messages":
                    chunk_text = extract_a1_stream_chunk_text(data)
                    visible_delta = consume_a1_solution_stream_delta(chunk_text, solution_stream_state)
                    if visible_delta:
                        yield {
                            "type": "assistant_delta",
                            "content": visible_delta,
                            "metadata": {"source": "llm_token"},
                        }
                    continue

                if mode != "values":
                    continue

                final_state = data
                approval_events, suppress_legacy = self._consume_approval_stream_events(data)
                if approval_events or suppress_legacy:
                    solution_stream_state = {"inside": False, "closed": False, "buffer": ""}
                    yield from approval_events
                    if suppress_legacy:
                        continue

                message = data["messages"][-1]
                trailing_delta = flush_a1_solution_stream_delta(solution_stream_state)
                if trailing_delta:
                    yield {
                        "type": "assistant_delta",
                        "content": trailing_delta,
                        "metadata": {"source": "llm_token"},
                    }
                out = pretty_print(message)
                self.log.append(out)
                solution_stream_state = {"inside": False, "closed": False, "buffer": ""}
                yield {"output": out}
        finally:
            self._evict_checkpointer_thread(thread_id)

        self._conversation_state = final_state

    def update_system_prompt_with_selected_resources(self, selected_resources):
        """Update the system prompt with the selected resources."""
        tool_desc = build_retrieval_tool_descriptions(
            selected_resources["tools"],
            getattr(self, "module2api", None),
        )
        custom_data_map = getattr(self, "_custom_data", None)
        custom_software_map = getattr(self, "_custom_software", None)
        custom_tools_map = getattr(self, "_custom_tools", None)
        data_lake_with_desc = build_configure_data_lake_items(
            selected_resources["data_lake"],
            self.data_lake_dict,
            custom_data=None,
        )
        custom_tools = build_configure_custom_tools(custom_tools_map)
        custom_data = build_configure_custom_data(custom_data_map)
        custom_software = build_configure_custom_software(custom_software_map)
        know_how_docs = selected_resources.get("know_how", [])

        self.system_prompt = self._generate_system_prompt(
            tool_desc=tool_desc,
            data_lake_content=data_lake_with_desc,
            library_content_list=selected_resources["libraries"],
            self_critic=getattr(self, "self_critic", False),
            is_retrieval=True,
            custom_tools=custom_tools if custom_tools else None,
            custom_data=custom_data if custom_data else None,
            custom_software=custom_software if custom_software else None,
            know_how_docs=know_how_docs if know_how_docs else None,
        )

        # Print the raw system prompt for debugging
        # print("\n" + "="*20 + " RAW SYSTEM PROMPT FROM AGENT " + "="*20)
        # print(self.system_prompt)
        # print("="*70 + "\n")

    def result_formatting(self, output_class, task_intention):
        self.format_check_prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    (
                        "You are evaluateGPT, tasked with extract and parse the task output based on the history of an agent. "
                        "Review the entire history of messages provided. "
                        "Here is the task output requirement: \n"
                        f"'{task_intention.replace('{', '{{').replace('}', '}}')}'.\n"
                    ),
                ),
                ("placeholder", "{messages}"),
            ]
        )

        checker_llm = self.format_check_prompt | self.llm.with_structured_output(output_class)
        result = checker_llm.invoke({"messages": [("user", str(self.log))]}).dict()
        return result

    def _parse_tool_calls_from_code(self, code: str) -> list[str]:
        """Parse code to detect imported tools by looking for import statements.

        Args:
            code: The Python code to parse

        Returns:
            List of detected tool names
        """
        module2api = getattr(self, "module2api", {})
        custom_functions = getattr(self, "_custom_functions", {})
        return parse_tool_calls_from_code(code, module2api, custom_functions)

    def _parse_tool_calls_with_modules(self, code: str) -> list[tuple[str, str]]:
        """Parse code to detect imported tools and their modules.

        Args:
            code: The Python code to parse

        Returns:
            List of tuples (tool_name, module_name)
        """
        module2api = getattr(self, "module2api", {})
        custom_functions = getattr(self, "_custom_functions", {})
        return parse_tool_calls_with_modules(code, module2api, custom_functions)

    def _inject_custom_functions_to_repl(self):
        """Inject custom functions into the Python REPL execution environment.
        This makes custom tools available during code execution.
        """
        custom_functions = getattr(self, "_custom_functions", {})
        inject_custom_functions_to_repl(custom_functions)

    def create_mcp_server(self, tool_modules=None):
        """
        Create an MCP server object that exposes internal Biomni tools.
        This gives you control over when and how to run the server.

        Args:
            tool_modules: List of module names to expose (default: all in self.module2api)

        Returns:
            FastMCP server object that you can run manually
        """
        import importlib

        from mcp.server.fastmcp import FastMCP

        mcp = FastMCP("BiomniTools")
        modules = tool_modules or list(self.module2api.keys())

        registered_tools = 0

        for module_name in modules:
            try:
                # Import the actual module
                module = importlib.import_module(module_name)
                # Get tools for this module
                module_tools = self.module2api.get(module_name, [])

                for tool_schema in module_tools:
                    tool_name = tool_schema.get("name")
                    if not tool_name:
                        continue

                    try:
                        # Get the actual function
                        fn = getattr(module, tool_name, None)
                        if fn is None:
                            fn = getattr(self, "_custom_functions", {}).get(tool_name)

                        if fn is None:
                            print(f"Warning: Could not find function '{tool_name}' in module '{module_name}'")
                            continue

                        # Extract parameters from your specific schema format
                        required_params = tool_schema.get("required_parameters", [])
                        optional_params = tool_schema.get("optional_parameters", [])

                        # Generate the wrapper function
                        wrapper_func = self._generate_mcp_wrapper_from_biomni_schema(
                            fn, tool_name, required_params, optional_params
                        )

                        # Register with MCP
                        mcp.tool()(wrapper_func)
                        registered_tools += 1

                    except Exception as e:
                        print(f"Warning: Failed to register tool '{tool_name}': {e}")
                        continue

            except ImportError as e:
                print(f"Warning: Could not import module '{module_name}': {e}")
                continue

        print(f"Created MCP server with {registered_tools} tools")
        return mcp

    def save_conversation_history(self, filepath: str, include_images: bool = True, save_pdf: bool = True) -> None:
        """Save the complete conversation history as PDF only.

        This function generates and saves the complete conversation history from the agent's
        log and conversation state. It creates a temporary markdown file with formatted content
        including steps, code execution, observations, and optionally images, then converts it
        to PDF format. The markdown file is automatically cleaned up after PDF conversion.

        Args:
            filepath: Path where to save the PDF file (without extension). If the path doesn't
                    end with .pdf, it will be automatically appended.
            include_images: Whether to include captured plots and images in the output.
                          Defaults to True.
            save_pdf: Whether to save as PDF. Defaults to True. If False, no file is saved.

        Note:
            The function includes a 60-second timeout for PDF generation to prevent
            hanging. A temporary markdown file is created and automatically deleted.
        """
        if not save_pdf:
            save_conversation_report_pdf(
                filepath,
                markdown_content="",
                convert_markdown_to_pdf=self._convert_markdown_to_pdf,
                save_pdf=False,
                timeout_seconds=60,
                step_count=len(self.log),
            )
            return

        markdown_content = self._generate_markdown_content(include_images)
        save_conversation_report_pdf(
            filepath,
            markdown_content=markdown_content,
            convert_markdown_to_pdf=self._convert_markdown_to_pdf,
            save_pdf=True,
            timeout_seconds=60,
            step_count=len(self.log),
        )

    def _generate_markdown_content(self, include_images: bool = True) -> str:
        """Generate markdown content from conversation history using both log and conversation state.

        This function processes the agent's conversation history from either the conversation
        state (if available) or the internal log to create a formatted markdown document.
        It handles step numbering, message processing, and content formatting.

        Args:
            include_images: Whether to include captured plots and images in the output.
                          Defaults to True.

        Returns:
            Formatted markdown string containing the complete conversation history
            with proper step numbering and content structure.
        """

        messages = self._get_messages_for_processing()
        return generate_conversation_markdown(
            messages,
            include_images=include_images,
            execution_results=getattr(self, "_execution_results", None),
            parse_tool_calls_with_modules=self._parse_tool_calls_with_modules,
        )

    def _get_messages_for_processing(self):
        """Get messages from conversation state or fallback to log.

        This function determines the best source for conversation messages, prioritizing
        the conversation state if available, otherwise falling back to the internal log.
        It normalizes the messages into a unified format for processing.

        Returns:
            List of normalized message dictionaries with 'content', 'type', and 'original' keys
        """
        conversation_state = getattr(self, "_conversation_state", None)

        if conversation_state and hasattr(conversation_state, "get") and "messages" in conversation_state:
            return self._normalize_conversation_state_messages(conversation_state["messages"])
        else:
            return self._normalize_log_messages(self.log)

    def _normalize_conversation_state_messages(self, messages):
        """Convert conversation state messages to unified format.

        This function takes LangChain message objects from the conversation state and
        converts them into a standardized dictionary format that the markdown generation
        system can work with. It extracts content and determines message types.

        Args:
            messages: List of LangChain message objects (HumanMessage, AIMessage, etc.)

        Returns:
            List of normalized message dictionaries with 'content', 'type', and 'original' keys
        """
        return normalize_conversation_state_messages(
            messages,
            human_message_type=HumanMessage,
            ai_message_type=AIMessage,
        )

    def _normalize_log_messages(self, log_entries):
        """Convert log entries to unified format.

        This function takes internal log entries and converts them into the same
        standardized format as conversation state messages. It parses the log format
        to determine message types and extract content.

        Args:
            log_entries: List of log entry strings from the agent's internal log

        Returns:
            List of normalized message dictionaries with 'content', 'type', and 'original' keys
        """
        return normalize_log_messages(log_entries)

    def _process_message(self, message_data, content, step_number, first_human_shown, added_plots, include_images):
        """Process a normalized message record for conversation-history reports."""
        content, step_number, first_human_shown, _added_plots = append_message_to_report(
            message_data,
            content=content,
            step_number=step_number,
            first_human_shown=first_human_shown,
            added_plots=added_plots,
            include_images=include_images,
            execution_results=getattr(self, "_execution_results", None),
            parse_tool_calls_with_modules=self._parse_tool_calls_with_modules,
        )
        return content, step_number, first_human_shown

    def _process_human_message(self, clean_output, content, step_number, first_human_shown):
        """Process human messages.

        This function handles human messages in the conversation history. It identifies
        parsing error messages and displays them appropriately, or formats the first
        human prompt as a special section.

        Args:
            clean_output: Cleaned message content with ANSI codes removed
            content: Current markdown content string
            step_number: Current step number counter (unchanged for human messages)
            first_human_shown: Boolean flag indicating if first human message was shown

        Returns:
            Tuple of (updated_content, step_number, updated_first_human_shown)

        Note:
            Human messages don't increment the step counter as they are not considered
            steps in the agent's process.
        """
        content, first_human_shown = format_human_message_for_report(
            clean_output,
            content=content,
            first_human_shown=first_human_shown,
        )
        return content, step_number, first_human_shown  # step_number unchanged

    def _process_ai_message(self, clean_output, content, step_number, added_plots, include_images):
        """Process AI messages.

        This function delegates legacy report rendering for AI messages to the
        conversation report seam while preserving the A1 method boundary used by
        existing report generation code.
        """
        content, step_number, added_plots = append_ai_message_to_report(
            clean_output,
            content=content,
            step_number=step_number,
            added_plots=added_plots,
            include_images=include_images,
            execution_results=getattr(self, "_execution_results", None),
            parse_tool_calls_with_modules=self._parse_tool_calls_with_modules,
        )
        return content, step_number, True

    def _process_other_message(
        self, clean_output, content, step_number, first_human_shown, added_plots, include_images
    ):
        """Process other message types.

        This function handles message types that are neither human nor AI messages.
        It checks for observation tags and processes them accordingly, or adds the
        content as regular text.

        Args:
            clean_output: Cleaned message content with ANSI codes removed
            content: Current markdown content string
            step_number: Current step number counter
            first_human_shown: Boolean flag indicating if first human message was shown
            added_plots: Set of already added plot data to avoid duplicates
            include_images: Whether to include images in the output

        Returns:
            Tuple of (updated_content, step_number, first_human_shown)
        """
        content = format_other_message_for_report(clean_output, content=content)
        return content, step_number, first_human_shown

    def _process_execution_with_results(self, clean_output, content, added_plots, include_images, execution_results):
        """Process AI message with execution results.

        This function handles AI messages that have associated execution results.
        It finds the matching execution result and adds any captured plots or images
        to the content.

        Args:
            clean_output: Cleaned message content with ANSI codes removed
            content: Current markdown content string
            added_plots: Set of already added plot data to avoid duplicates
            include_images: Whether to include images in the output
            execution_results: List of execution result dictionaries

        Returns:
            Tuple of (updated_content, updated_added_plots)
        """
        matching_execution = find_matching_execution(clean_output, execution_results)

        if matching_execution:
            content = self._format_and_add_content(clean_output, content)
            content, added_plots = self._add_execution_plots(matching_execution, content, added_plots, include_images)
        else:
            content = self._format_and_add_content(clean_output, content)

        return content, added_plots

    def _format_and_add_content(self, clean_output, content):
        """Format and add content to markdown.

        This function applies formatting to AI message content before adding it to the
        markdown. It processes lists, execute tags, and tool calls to create properly
        formatted markdown content.

        Args:
            clean_output: Cleaned message content with ANSI codes removed
            content: Current markdown content string

        Returns:
            Updated markdown content string with formatted content added
        """
        formatted_content = format_ai_content_for_report(
            clean_output,
            parse_tool_calls_with_modules=self._parse_tool_calls_with_modules,
        )
        return content + f"{formatted_content}\n\n"

    def _add_execution_plots(self, matching_execution, content, added_plots, include_images):
        """Add plots from execution results.

        This function adds captured plots and images from execution results to the
        markdown content. It prevents duplicate plots from being added multiple times.

        Args:
            matching_execution: Execution result dictionary containing image data
            content: Current markdown content string
            added_plots: Set of already added plot data to avoid duplicates
            include_images: Whether to include images in the output

        Returns:
            Tuple of (updated_content, updated_added_plots)
        """
        return add_execution_plots_to_markdown(
            content,
            matching_execution,
            added_plots,
            include_images=include_images,
        )

    def _process_regular_ai_message(self, clean_output, content):
        """Process regular AI message without execution results.

        This function handles AI messages that don't have associated execution results.
        It applies standard formatting and adds the content to the markdown.

        Args:
            clean_output: Cleaned message content with ANSI codes removed
            content: Current markdown content string

        Returns:
            Updated markdown content string with formatted content added
        """
        return self._format_and_add_content(clean_output, content)

    def _convert_markdown_to_pdf(self, markdown_path: str, pdf_path: str) -> None:
        """Convert markdown file to PDF using weasyprint or markdown2pdf.

        This function is a wrapper around the utility function for converting markdown
        to PDF. It provides a clean interface for the agent to convert conversation
        history to PDF format.

        Args:
            markdown_path: Path to the input markdown file
            pdf_path: Path where the output PDF file should be saved

        Note:
            This function delegates to the convert_markdown_to_pdf utility function
            which handles multiple PDF conversion libraries and fallbacks.
        """
        convert_markdown_to_pdf(markdown_path, pdf_path)

    def _clear_execution_plots(self):
        """Clear execution plots before new execution.

        This function clears any previously captured plots from the execution environment
        before starting a new execution. This prevents old plots from appearing in
        new execution results.

        Note:
            This function calls the clear_captured_plots utility function and handles
            any exceptions gracefully to prevent execution failures.
        """
        try:
            from biomni.tool.support_tools import clear_captured_plots

            clear_captured_plots()
        except Exception as e:
            print(f"Warning: Could not clear execution plots: {e}")

    def _generate_mcp_wrapper_from_biomni_schema(self, original_func, func_name, required_params, optional_params):
        """Generate wrapper function based on Biomni schema format."""
        import inspect

        # Combine all parameters
        all_params = required_params + optional_params

        if not all_params:
            # No parameters
            def wrapper() -> dict:
                try:
                    result = original_func()
                    if isinstance(result, dict):
                        return result
                    return {"result": result}
                except Exception as e:
                    return {"error": str(e)}

            wrapper.__name__ = func_name
            wrapper.__doc__ = original_func.__doc__
            return wrapper

        else:
            # Has parameters
            def wrapper(**kwargs) -> dict:
                try:
                    # Build arguments dict
                    filtered_kwargs = {}

                    # Add required parameters
                    for param_info in required_params:
                        param_name = param_info["name"]
                        if param_name in kwargs and kwargs[param_name] is not None:
                            filtered_kwargs[param_name] = kwargs[param_name]

                    # Add optional parameters only if provided and not None
                    for param_info in optional_params:
                        param_name = param_info["name"]
                        if param_name in kwargs and kwargs[param_name] is not None:
                            filtered_kwargs[param_name] = kwargs[param_name]

                    result = original_func(**filtered_kwargs)
                    if isinstance(result, dict):
                        return result
                    return {"result": result}
                except Exception as e:
                    return {"error": str(e)}

            # Set function metadata
            wrapper.__name__ = func_name
            wrapper.__doc__ = original_func.__doc__

            # Create proper signature
            new_params = []

            # Map your types to Python types
            type_map = {"str": str, "int": int, "float": float, "bool": bool, "List[str]": list[str], "dict": dict}

            # Add required parameters
            for param_info in required_params:
                param_name = param_info["name"]
                param_type_str = param_info["type"]
                param_type = type_map.get(param_type_str, str)

                new_params.append(inspect.Parameter(param_name, inspect.Parameter.KEYWORD_ONLY, annotation=param_type))

            # Add optional parameters
            for param_info in optional_params:
                param_name = param_info["name"]
                param_type_str = param_info["type"]
                param_type = type_map.get(param_type_str, str)

                # Make it optional
                optional_type = param_type | None

                new_params.append(
                    inspect.Parameter(
                        param_name, inspect.Parameter.KEYWORD_ONLY, default=None, annotation=optional_type
                    )
                )

            # Set the signature
            wrapper.__signature__ = inspect.Signature(new_params, return_annotation=dict)

            return wrapper

    def launch_gradio_demo(self, thread_id=42, share=False, server_name="0.0.0.0", require_verification=False):
        """Launch a full-featured Gradio UI for the A1 agent (adapted from codeact_copilot).

        Args:
            thread_id: Thread ID for the conversation
            share: Whether to create a public shareable link
            server_name: Server name/IP to bind to (default: "0.0.0.0")
            require_verification: If True, requires access code verification

        Example:
            >>> agent = A1()
            >>> agent.launch_gradio_demo()
        """
        try:
            import gradio as gr
            from gradio import ChatMessage
        except ImportError:
            raise ImportError("Gradio is not installed. Please install it with: pip install gradio") from None

        import os
        from time import time

        self.main_history_copy = []

        # Available access codes (if verification is required)
        available_access_codes = ["Biomni2025"]

        # Function for verification page
        def verify_access_code(code):
            if code in available_access_codes:
                return gr.update(visible=False), gr.update(visible=True), gr.update(visible=False)
            else:
                return (
                    gr.update(visible=True),
                    gr.update(visible=False),
                    gr.update(value="Incorrect access code. Please check your access code.", visible=True),
                )

        def generate_response(prompt_input, inner_history=None, main_history=None):
            if main_history is None:
                main_history = []
            if inner_history is None:
                inner_history = []
            text_input = prompt_input.get("text", "")
            files = prompt_input.get("files", [])

            user_history_entry, turn_start_payloads = build_gradio_turn_start_payloads(text_input)
            self.main_history_copy.append(user_history_entry)

            # Add user and "Executor is working on it" messages
            for payload in turn_start_payloads:
                main_history.append(ChatMessage(**payload))
            yield inner_history, main_history

            # Process uploaded files if any
            text_input = append_uploaded_file_prompts(text_input, files)

            agent_messages = build_gradio_agent_messages(
                self.main_history_copy,
                text_input,
                human_message_factory=lambda content: HumanMessage(content=content),
                ai_message_factory=lambda content: AIMessage(content=content),
            )

            # Prepare inputs for the agent
            inputs, config = build_gradio_agent_run_request(agent_messages, thread_id=thread_id)

            # Stream the agent's responses
            t = time()
            solution_found = False

            # Configure the agent with tool retrieval if needed
            retrieval_msg = None
            if self.use_tool_retriever:
                print("Using tool retriever...")
                retrieval_msg = append_gradio_retrieval_pending_message(
                    inner_history,
                    message_factory=lambda payload: ChatMessage(**payload),
                )
                yield inner_history, main_history

                try:
                    prepare_gradio_retrieval_context(self, text_input)
                    if finish_gradio_retrieval_pending_message(inner_history, retrieval_msg):
                        yield inner_history, main_history
                except Exception as e:
                    print(f"Warning: Tool retrieval failed: {e}")
                    print("Continuing without tool retrieval...")
                    fail_open_gradio_retrieval_message(
                        inner_history,
                        retrieval_msg,
                        message_factory=lambda payload: ChatMessage(**payload),
                    )
                    yield inner_history, main_history

            # Keep track of code execution messages
            code_execution_messages = []

            # Stream the agent's responses
            for s in self.app.stream(inputs, stream_mode="values", config=config):
                t_step = time() - t
                message = s["messages"][-1]

                # Skip the first message which is the input task
                if should_skip_gradio_stream_message(message.content, text_input):
                    t = time()
                    continue

                # Process the message
                if isinstance(message.content, str):
                    # Extract thinking/reasoning part (text before any tags)
                    thinking = extract_gradio_reasoning_before_action_tag(message.content)
                    if thinking:
                        inner_history.append(ChatMessage(**build_reasoning_message_payload(thinking)))
                        yield inner_history, main_history

                    # Check for solution tag
                    solution = extract_last_a1_xml_tag(message.content, "solution")
                    if solution and not solution_found:
                        main_history.append(ChatMessage(**build_solution_message_payload(solution)))
                        self.main_history_copy += [{"role": "assistant", "content": solution}]
                        solution_found = True
                        yield inner_history, main_history

                    # Check for execute tag
                    code = extract_first_gradio_xml_tag(message.content, "execute")
                    if code:
                        language, code = normalize_gradio_execution_code(code)

                        code_msg = ChatMessage(
                            **build_code_execution_message_payload(code, language=language, start_time=t)
                        )
                        inner_history.append(code_msg)
                        code_execution_messages.append(code_msg)
                        yield inner_history, main_history

                    # Check for observation
                    observation = extract_first_gradio_xml_tag(message.content, "observation")
                    if observation:
                        # Update the status of the most recent code execution message
                        mark_latest_gradio_code_execution_done(code_execution_messages, duration=t_step)

                        # Create a new message for the observation
                        inner_history.append(
                            ChatMessage(**build_observation_message_payload(observation, duration=t_step))
                        )
                        yield inner_history, main_history

                        # Check for file paths in the observation
                        file_preview_payloads = build_observation_file_preview_payloads(
                            observation,
                            agent_root=getattr(self, "path", None),
                            image_factory=gr.Image,
                        )
                        if file_preview_payloads:
                            for payload in file_preview_payloads:
                                inner_history.append(ChatMessage(**payload))

                            yield inner_history, main_history

                t = time()

            # If no solution was found, add the final message
            if not solution_found:
                final_payload, history_content = build_gradio_final_response_payload(
                    s["messages"][-1].content if s["messages"] else ""
                )
                main_history.append(ChatMessage(**final_payload))
                self.main_history_copy += [{"role": "assistant", "content": history_content}]

            # Add completion message
            inner_history.append(ChatMessage(**build_completion_message_payload()))
            yield inner_history, main_history

        self._debug_generate_response = generate_response
        if os.environ.get("BIOMNI_EXPOSE_DEBUG_GENERATE_RESPONSE") == "1":
            return generate_response

        def like(data: gr.LikeData):
            print("User liked the response")
            print(f"Index: {data.index}, Liked: {data.liked}")

        # Create the Gradio interface
        with gr.Blocks() as demo:
            # Verification page (if enabled)
            verification_container = gr.Group(visible=require_verification)
            main_interface_container = gr.Group(visible=not require_verification)

            with verification_container:
                gr.Markdown("# Biomni A1 Agent - Access Verification")
                gr.Markdown("Please enter your access code to continue.")
                access_code_input = gr.Textbox(label="Access Code", type="password")
                access_error_msg = gr.Markdown(visible=False)
                verify_btn = gr.Button("Verify Access")
                verify_btn.click(
                    fn=verify_access_code,
                    inputs=[access_code_input],
                    outputs=[verification_container, main_interface_container, access_error_msg],
                )

            # Main interface
            with main_interface_container:
                with gr.Row():
                    with gr.Column(scale=1):
                        main_chatbot = gr.Chatbot(
                            label="Biomni A1 Agent",
                            type="messages",
                            height=800,
                            show_copy_button=True,
                            show_share_button=True,
                        )
                    with gr.Column(scale=1):
                        innerloop_chatbot = gr.Chatbot(
                            label="Biomni Executor",
                            type="messages",
                            height=800,
                            show_copy_button=True,
                            show_share_button=True,
                        )

                with gr.Row():
                    prompt_input = gr.MultimodalTextbox(
                        interactive=True,
                        file_count="multiple",
                        placeholder="Ask something or upload a file...",
                        show_label=False,
                    )

                # Bind submission
                prompt_input.submit(
                    generate_response,
                    [prompt_input, innerloop_chatbot, main_chatbot],
                    [innerloop_chatbot, main_chatbot],
                ).then(lambda: gr.MultimodalTextbox(value=None), None, [prompt_input])
                main_chatbot.like(like)

        # Launch
        print(f"Launching Gradio demo on {server_name}:7860")
        demo.launch(share=share, server_name=server_name)
