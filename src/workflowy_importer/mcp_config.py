"""Explicit operator setup of a separate, scoped 1Password MCP credential."""
from __future__ import annotations

import asyncio
import json
import os
import resource
import subprocess
from pathlib import Path

from .credentials import (CredentialError, MCP_FIELD, MCP_REFERENCE, _reader_environment,
                          load_mcp_url, mcp_reference_configured)
from .mcp_client import connect_native, validate_url


def clipboard_link() -> str:
    """Read only on explicit operator request; never forward clipboard contents."""
    try:
        proc = subprocess.run(["wl-paste", "--no-newline", "--type", "text"],
                              capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise CredentialError("Workflowy connection link is not available in the clipboard") from None
    if proc.returncode:
        raise CredentialError("Workflowy connection link is not available in the clipboard")
    return validate_url(proc.stdout.strip())


def _local_operator() -> None:
    # Do not strip remote-session markers before invoking the desktop helper.
    blocked = {"SSH_TTY", "SSH_CLIENT", "SSH_CONNECTION", "OP_ACCOUNT", "OP_CONFIG_DIR",
               "OP_SERVICE_ACCOUNT_TOKEN", "OP_CONNECT_HOST", "OP_CONNECT_TOKEN"}
    if any(k in blocked or k.startswith("OP_SESSION") for k in os.environ):
        raise CredentialError("Use a local Fedora terminal with your desktop 1Password account.")


def store_mcp_link(link: str, *, prepared_create: bool = False) -> None:
    """Only explicit operator setup can use the separate desktop helper."""
    link = validate_url(link)
    if not mcp_reference_configured():
        raise CredentialError("Prepare the dedicated 1Password profile first.")
    if not prepared_create and load_mcp_url() == link:
        return
    _local_operator()
    mode = "create" if prepared_create else "update"
    writer = Path.home() / ".local/bin/op-runtime-set"
    expected = {"ref": MCP_REFERENCE, "field": MCP_FIELD,
                "action": "created" if prepared_create else "updated"}
    environment = _reader_environment()
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE"):
        if name in os.environ:
            environment[name] = os.environ[name]
    try:
        proc = subprocess.run(
            [str(writer), "--ref", MCP_REFERENCE, "--field", MCP_FIELD, "--mode", mode],
            input=link, capture_output=True, encoding="utf-8", env=environment,
            check=False,
        )
        if proc.returncode or json.loads(proc.stdout) != expected:
            raise ValueError
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise CredentialError("1Password write not confirmed. Inspect the item before retrying.") from None
    if load_mcp_url() != link:
        raise CredentialError("1Password readback failed. Do not retry the write automatically.")


async def configure_from_clipboard(*, prepared_create: bool = False) -> dict:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    _local_operator()
    if not mcp_reference_configured():
        raise CredentialError("Prepare the dedicated 1Password profile first.")
    link = clipboard_link()
    async with connect_native(link):
        pass
    await asyncio.to_thread(store_mcp_link, link, prepared_create=prepared_create)
    return {"configured": True, "reference": MCP_REFERENCE, "handshake": True, "vault_readback": True}
