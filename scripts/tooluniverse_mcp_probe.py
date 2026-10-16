"""Opt-in command-line probe for the ToolUniverse MCP provider."""

from __future__ import annotations

import argparse
import asyncio
import json

from services.tooluniverse_mcp import query_protein_function


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accession", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--timeout", type=float, default=20)
    parser.add_argument("--server-command", nargs=argparse.REMAINDER, help="Trusted operator command; must be last")
    args = parser.parse_args()
    try:
        result = asyncio.run(
            query_protein_function(
                accession=args.accession,
                run_id=args.run_id,
                command=tuple(args.server_command) if args.server_command is not None else None,
                timeout_seconds=args.timeout,
            )
        )
    except ValueError:
        print(json.dumps({"status": "invalid_input"}))
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] in {"protocol_ok", "disabled"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
