"""Dependency-free, offline MCP JSON-RPC fixture. Never calls real APIs."""

import json
import os
import subprocess
import sys
import time

MODE = sys.argv[1]
TOOL = "UniProt_get_function_by_accession"

# A fresh cwd/environment must be used instead of the caller's workspace.
assert os.getcwd() == os.environ["HOME"] == os.environ["TMPDIR"]
assert not any(
    key.startswith("BIOMNI_")
    or key.endswith("API_KEY")
    or key
    in {
        "UNRELATED_SECRET",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
    }
    for key in os.environ
)

if len(sys.argv) > 2:
    with open(sys.argv[2], "w") as marker:
        marker.write(str(os.getpid()))
        if MODE == "hang_descendant":
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(60)"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            marker.write(f"\n{child.pid}")

for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if "id" not in request:
        continue
    hanging_method = {"initialize": "hang_initialize", "tools/list": "hang_list", "tools/call": "hang_call"}
    if MODE == hanging_method.get(method) or (MODE == "hang_descendant" and method == "tools/call"):
        time.sleep(60)
    if method == "initialize":
        result = {
            "protocolVersion": request["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake-tooluniverse", "version": "test-not-a-release"},
        }
    elif method == "tools/list":
        result = {
            "tools": []
            if MODE in {"missing_tool", "paginated"} and not request.get("params", {}).get("cursor")
            else [
                {
                    "name": TOOL,
                    "description": "Offline test only",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"accession": {"type": "string"}},
                        "required": ["accession"],
                        "additionalProperties": False,
                    },
                }
            ]
        }
        if MODE == "paginated" and not request.get("params", {}).get("cursor"):
            result["nextCursor"] = "page-2"
    elif method == "tools/call":
        assert request["params"]["name"] == TOOL
        assert request["params"]["arguments"] == {"accession": "P05067"}
        if MODE == "disconnect":
            break
        content = [
            {"type": "text", "text": "Protein function for P05067"},
            {"type": "text", "text": "Public source only"},
        ]
        if MODE == "semantic_error":
            content = [{"type": "text", "text": '{"error":"upstream unavailable"}'}]
        elif MODE == "oversized":
            content = [{"type": "text", "text": "x" * 70000}]
        elif MODE == "empty":
            content = []
        elif MODE == "blank_text":
            content = [{"type": "text", "text": "  "}]
        elif MODE == "resource":
            content = [{"type": "resource", "resource": {"uri": "file:///private.txt", "text": "must not expose"}}]
        result = {"content": content, "isError": MODE == "mcp_error"}
        if MODE in {"structured_success", "structured_error"}:
            result["content"] = []
            result["structuredContent"] = (
                {"result": ["function"]} if MODE == "structured_success" else {"status": "error"}
            )
    else:
        raise AssertionError(f"Unexpected RPC method {method}")
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
