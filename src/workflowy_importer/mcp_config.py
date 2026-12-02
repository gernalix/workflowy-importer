"""Explicit operator setup of a separate, scoped Bitwarden MCP credential."""
from __future__ import annotations

import asyncio
import json
import os
import resource
import stat
import subprocess
import tempfile
from pathlib import Path

from .credentials import CredentialError, MCP_FIELD, MCP_REFERENCE, load_mcp_url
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


def _entry(action: str, *, identifier: str | None = None, payload: dict | None = None) -> dict:
    argv = [str(Path.home() / ".local/bin/bws-entry"), action]
    if identifier is not None:
        argv.append(identifier)
    try:
        proc = subprocess.run(argv, input=json.dumps(payload) if payload is not None else "",
                              capture_output=True, text=True, timeout=60, check=False)
        if proc.returncode:
            raise CredentialError("Bitwarden write not confirmed; inspect state before retrying")
        result = json.loads(proc.stdout)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise CredentialError("Bitwarden write not confirmed; inspect state before retrying") from None


def _check_receipt(receipt: dict, config: dict, identifier: str | None = None):
    if (receipt.get("key") != MCP_REFERENCE or receipt.get("projectId") != config.get("projectId")
            or not isinstance(receipt.get("id"), str)
            or (identifier is not None and receipt["id"] != identifier)):
        raise CredentialError("Unexpected Bitwarden credential identity; no automatic retry")


def store_mcp_link(link: str) -> None:
    link = validate_url(link)
    path = Path.home() / ".config/bws/references.json"
    try:
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise CredentialError("Bitwarden reference file must be a private regular file")
        before = path.read_bytes()
        config = json.loads(before)
        refs = config["references"]
        if config["host"] != "fedora" or not isinstance(refs, dict):
            raise CredentialError("Expected the existing scoped Fedora Bitwarden runtime")
    except (OSError, ValueError, KeyError, TypeError):
        raise CredentialError("Bitwarden reference configuration unavailable") from None
    if MCP_REFERENCE in config.get("readOnlyReferences", {}):
        raise CredentialError("Native credential reference is read-only")
    value = f"{MCP_FIELD}={link}\n"
    if MCP_REFERENCE in refs:
        identifier = refs[MCP_REFERENCE]["id"]
        receipt = _entry("inspect", identifier=identifier)
        _check_receipt(receipt, config, identifier)
        receipt = _entry("update", identifier=identifier, payload={
            "expectedRevision": receipt["revisionDate"], "value": value,
        })
        _check_receipt(receipt, config, identifier)
    else:
        receipt = _entry("create", payload={
            "key": MCP_REFERENCE, "value": value,
            "note": "Workflowy Desktop loopback connection; dedicated native MCP credential.",
        })
        _check_receipt(receipt, config)
        identifier = receipt["id"]
        # The existing API credential and all other reference metadata stay intact.
        # If another owner changed the configuration, leave the created vault item
        # intact and stop rather than replacing their changes or creating again.
        if path.read_bytes() != before:
            raise CredentialError(f"Vault item created ({identifier}); reference file changed, manual reconciliation needed")
        refs[MCP_REFERENCE] = {"id": identifier}
        temp_name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
                temp_name = temp.name
                os.fchmod(temp.fileno(), 0o600)
                json.dump(config, temp, indent=2)
                temp.write("\n")
                temp.flush()
                os.fsync(temp.fileno())
            if path.read_bytes() != before:
                raise CredentialError(f"Vault item created ({identifier}); reference file changed, manual reconciliation needed")
            os.replace(temp_name, path)
        finally:
            if temp_name is not None and os.path.exists(temp_name):
                os.unlink(temp_name)
    if load_mcp_url() != link:
        raise CredentialError("Vault readback failed; do not repeat the write blindly")


async def configure_from_clipboard() -> dict:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    link = clipboard_link()
    async with connect_native(link):
        pass
    await asyncio.to_thread(store_mcp_link, link)
    return {"configured": True, "reference": MCP_REFERENCE, "handshake": True, "vault_readback": True}
