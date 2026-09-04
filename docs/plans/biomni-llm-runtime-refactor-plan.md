# Biomni LLM/runtime refactor plan

## Goal

Make Biomni's LLM provider configuration testable and product-ready without replacing Biomni A1, changing the biomedical runtime path, or requiring official OpenAI-only assumptions. The runtime must continue to support OpenAI-compatible custom endpoints where `OPENAI_API_KEY` may only be an SDK compatibility variable.

## Current architecture

- `biomni/agent/a1.py` owns the biomedical agent loop and calls `get_llm(...)` with A1 stop sequences.
- `biomni/llm.py` constructs LangChain chat clients for OpenAI, Azure OpenAI, Anthropic, Ollama, Gemini, Bedrock, Groq, and Custom providers.
- `biomni/agent/runtime_factory.py` reads `BIOMNI_*` runtime environment variables and constructs A1.
- Custom endpoint headers are configured by `BIOMNI_CUSTOM_USER_AGENT`, `OPENAI_USER_AGENT`, and `BIOMNI_CUSTOM_HEADERS_JSON`.
- A1 token streaming exists behind `BIOMNI_ENABLE_A1_TOKEN_STREAMING`, but many visible UI updates still arrive at graph-step boundaries.

## Refactor direction

1. Keep `get_llm()` backward-compatible as the public factory.
2. Move provider/source/header normalization into a deep, testable module (`biomni.llm_config`).
3. Preserve A1 injection seams: do not rewrite `a1.py`; later steps may pass a resolved config/client through existing constructor arguments.
4. Add a streaming-capability descriptor before changing A1 streaming behavior, so the Fusion UI can distinguish token streaming, graph-step streaming, and tool/executor event streaming.
5. Keep custom OpenAI-compatible endpoints first-class; never assume official OpenAI semantics from environment variable names alone.

## Implementation slices

### Slice 1: provider config normalization

- Add `LLMConfig`, source detection, and custom header building helpers.
- Refactor `get_llm()` to consume those helpers without changing construction behavior.
- Tests cover explicit-argument precedence, `BiomniConfig` fallback, source autodetection, env override, and custom header validation.

### Slice 2: runtime factory config object

- Introduce a small runtime config object that normalizes `BIOMNI_*` variables once.
- Keep `create_a1_factory()` behavior identical.
- Tests cover invalid timeout fallback, custom endpoint/env mapping, and bool parsing.

### Slice 3: streaming capability reporting

- Add a provider capability helper that reports `token_streaming_supported`, `responses_api_required`, and `stop_sequences_supported`.
- Use it only for event metadata first; do not change A1 token behavior in the same slice.

### Slice 4: A1 injection seam

- Add optional client/config injection around A1 construction if needed by tests and runtime, but avoid wholesale `a1.py` rewrites.
- Preserve all legacy parsing/execution tests before and after any edit.

## Test strategy

- Unit/integration tests for `biomni.llm_config` through public helper functions and `get_llm()` patched at provider boundary.
- Existing A1 parsing, runtime adapter stream mapping, runtime service, Fusion API, and browser smoke remain the regression gate.
- No real provider network calls in unit tests.

## Non-goals

- Do not replace Biomni A1 with a TypeScript agent.
- Do not remove Gradio rollback in this plan.
- Do not hard-code official OpenAI-only behavior.
- Do not rewrite `a1.py` in one large pass.
