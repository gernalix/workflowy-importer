"""Small, loopback-only client for the official Workflowy Desktop MCP."""
from __future__ import annotations

import asyncio
import logging
import json
import re
import socket
from contextlib import asynccontextmanager
from datetime import timedelta
from urllib.parse import urlsplit

from .credentials import CredentialError, load_mcp_url

_HANDLE = re.compile(r"^[0-9a-f]{12}$")
_LINE_HANDLE = re.compile(r"^\s*\[([0-9a-f]{12})\]", re.MULTILINE)
_URL = re.compile(r"http://127\.0\.0\.1:([0-9]{1,5})/mcp/[A-Za-z0-9_-]+")


class NativeMCPError(RuntimeError):
    """Native request failed. Its mutation outcome may be unknown."""


class NativeUnavailable(NativeMCPError):
    """No connection was attempted: automatic routing may use REST."""


def validate_url(value: str) -> str:
    match = _URL.fullmatch(value) if isinstance(value, str) else None
    if not match or not 1024 <= int(match.group(1)) <= 49151:
        raise CredentialError("Invalid Workflowy MCP link: expected HTTP on 127.0.0.1 and a local MCP port")
    return value


def short_id(node_id: str) -> str:
    """Accept an official full UUID only; never guess a title or a short ID."""
    if not isinstance(node_id, str) or not re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", node_id
    ):
        raise ValueError("Expected a complete lowercase Workflowy UUID")
    return node_id[-12:]


def handles(text: str) -> list[str]:
    return _LINE_HANDLE.findall(text)


def named_handles(text: str) -> dict[str, str]:
    """Parse the quoted names of the official tree_seek result format."""
    result = {}
    for line in text.splitlines():
        match = re.match(r"^\s*\[([0-9a-f]{12})\]·*[^ ]+ (.+)$", line)
        if not match:
            continue
        handle, raw = match.groups()
        try:
            name, _ = json.JSONDecoder().raw_decode(raw)
        except ValueError:
            raise NativeMCPError("Unexpected native name format") from None
        if not isinstance(name, str) or handle in result:
            raise NativeMCPError("Ambiguous native node name")
        result[handle] = name
    return result


def _probe(url: str) -> None:
    try:
        with socket.create_connection(("127.0.0.1", urlsplit(url).port), timeout=1):
            pass
    except ConnectionRefusedError:
        raise NativeUnavailable("Workflowy Desktop MCP is not listening") from None
    except OSError:
        raise NativeMCPError("MCP connection could not be verified; refusing automatic fallback") from None


class NativeMCP:
    def __init__(self, session):
        self._session = session

    async def _call(self, tool: str, arguments: dict) -> dict:
        try:
            result = await self._session.call_tool(tool, arguments)
            data = result.structuredContent
            if result.isError or not isinstance(data, dict):
                raise NativeMCPError(f"{tool} did not confirm success")
            return data
        except Exception:
            # SDK exception strings can contain the token-bearing URL.
            raise NativeMCPError(
                f"{tool} failed; verify state before retrying or changing backend"
            ) from None

    async def seek(self, start: str, *, limit: int = 100, depth: int | None = None,
                   filters: dict | None = None, truncate: int = 50) -> str:
        req = {"start_from": start, "direction": "downward-deep",
               "limit": limit, "truncate_text_at": truncate}
        if depth is not None:
            req["max_match_edge_distance_from_start"] = depth
        if filters is not None:
            req["filter"] = filters
        data = await self._call("tree_seek", {"wait_any_match": False, "seek_requests": [req]})
        results = data.get("results")
        if not isinstance(results, list) or not all(isinstance(s, str) for s in results):
            raise NativeMCPError("Unexpected tree_seek response")
        return "\n".join(results)

    async def patch(self, requests: list[dict]) -> None:
        if not requests or len(requests) > 1024:
            raise ValueError("A native patch must contain 1–1024 operations")
        data = await self._call("tree_patch", {"requests": requests})
        if not isinstance(data.get("results"), list):
            raise NativeMCPError("Unexpected tree_patch response; verify state before retrying")


@asynccontextmanager
async def connect_native(url: str | None = None):
    """Select the local transport once. Never retry a mutation on another backend."""
    url = validate_url(load_mcp_url() if url is None else url)
    await asyncio.to_thread(_probe, url)
    try:
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
    except ImportError:
        raise NativeUnavailable("Optional MCP SDK is not installed") from None
    # The token is part of the URL. SDK and HTTP client logs must not emit it.
    # This context is used by a short-lived, single-writer command, not the bridge.
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    body_error = None
    try:
        async with httpx.AsyncClient(
            trust_env=False, follow_redirects=False, timeout=httpx.Timeout(30.0)
        ) as http:
            async with streamable_http_client(url, http_client=http) as (read, write, _):
                async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as session:
                    await session.initialize()
                    tools = {t.name for t in (await session.list_tools()).tools}
                    if not {"tree_seek", "tree_patch"} <= tools:
                        raise NativeMCPError("Expected official Workflowy MCP tools not available")
                    try:
                        yield NativeMCP(session)
                    except Exception as exc:
                        body_error = exc
    except Exception:
        raise NativeMCPError(
            "Workflowy MCP session failed; verify any attempted changes before retrying"
        ) from None
    finally:
        logging.disable(previous)
    if body_error is not None:
        raise body_error
