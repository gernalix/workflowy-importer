"""Native commands, separate from the existing cache and automation bridge."""
from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext

from .writer import writer

from .credentials import mcp_reference_configured
from .mcp_client import connect_native, NativeUnavailable
from .router import load_plan, rename


def _emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def run_native(args, api_factory) -> int:
    async def execute():
        if args.command == "mcp-status":
            from .mcp_config import clipboard_link
            if args.clipboard:
                link = clipboard_link()
            elif not mcp_reference_configured():
                _emit({"configured": False, "available": False})
                return 0
            else:
                link = None
            try:
                async with connect_native(link):
                    _emit({"configured": link is None, "available": True, "source": "vault" if link is None else "clipboard"})
            except NativeUnavailable:
                _emit({"available": False, "source": "vault" if link is None else "clipboard"})
                return 2
            return 0
        if args.command == "mcp-configure":
            from .mcp_config import configure_from_clipboard
            _emit(await configure_from_clipboard(prepared_create=args.prepared_create))
            return 0
        if args.command == "rename-nodes":
            plan = load_plan(args.plan)
            with (writer() if args.apply else nullcontext()), api_factory() as api:
                _emit(await rename(api, plan, backend=args.backend, apply=args.apply))
            return 0
        if args.command == "benchmark":
            from .benchmark import run_benchmark
            if not 16 <= args.nodes <= 1024:
                raise ValueError("Benchmark requires 16–1024 nodes")
            with writer(), api_factory() as api:
                # A benchmark measures a single attempt rather than hidden retry delays.
                api.max_retries = 0
                await run_benchmark(api, nodes=args.nodes, emit=_emit)
            return 0
        raise ValueError("Unknown native command")

    return asyncio.run(execute())
