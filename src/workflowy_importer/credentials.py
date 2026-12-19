from __future__ import annotations

import os
import json
import stat
import subprocess
import sys
from pathlib import Path

DEFAULT_SECRET_FILE = Path("~/.config/codex/secrets/workflowy-api-key").expanduser()
SYSTEMD_CREDENTIAL_NAME = "workflowy-api-key"
SECRET_SERVICE_ATTRIBUTES = (
    "application",
    "workflowy-importer",
    "credential",
    "workflowy-api-key",
)
PROVIDERS = ("auto", "1password", "systemd", "secret-service", "env", "legacy-file")


class CredentialError(RuntimeError):
    pass


def _onepassword_configured() -> bool:
    # Losing a reference, a keychain or a config file must not enable an old key.
    home = Path.home()
    return (os.path.lexists(home / ".config/1password-workflows/runtime.json")
            or os.path.lexists(home / ".local/bin/op-credential"))


def _reader_environment():
    return {key: os.environ[key] for key in (
        "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS", "XDG_CONFIG_HOME",
    ) if key in os.environ} | {"PATH": "/usr/bin:/bin"}


def _onepassword_field(field: str, *, reference: str = "FEDORA_WORKFLOWY_ENV") -> str:
    # The existing host runtime validates the project, strips its machine token,
    # and injects only this field. Child output stays in this private pipe.
    runtime = Path.home() / ".local/bin/op-credential"
    environment = _reader_environment()
    try:
        result = subprocess.run(
            [str(runtime), "--ref", reference, "--var", field, "--",
             sys.executable, "-IBS", "-c", "import os,sys;sys.stdout.write(os.environ[sys.argv[1]])", field],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, env=environment, timeout=55, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise CredentialError("1Password Workflowy credential is unavailable") from None
    if result.returncode:
        raise CredentialError("1Password Workflowy credential retrieval failed")
    if any(c in result.stdout for c in ("\0", "\r", "\n")):
        raise CredentialError("Invalid 1Password field")
    return _nonempty(result.stdout, "1Password")


def _onepassword_credential() -> str:
    return _onepassword_field("WORKFLOWY_API_KEY")


MCP_REFERENCE = "FEDORA_WORKFLOWY_MCP"
MCP_FIELD = "WORKFLOWY_MCP_URL"


def mcp_reference_configured() -> bool:
    path = Path.home() / ".config/1password-workflows/runtime.json"
    if not os.path.lexists(path):
        if _onepassword_configured():
            raise CredentialError("1Password profile is missing")
        return False
    try:
        data = json.loads(_read_protected_file(path))
        refs = data["references"]
        if not isinstance(refs, dict):
            raise ValueError
        return MCP_REFERENCE in refs
    except (OSError, ValueError, KeyError, TypeError):
        raise CredentialError("1Password reference configuration is invalid") from None


def load_mcp_url() -> str:
    """Dedicated native connection link from the existing scoped vault."""
    return _onepassword_field(MCP_FIELD, reference=MCP_REFERENCE)


def load_capture_token() -> str:
    """Dedicated capture pairing key: vault only, with no legacy fallback."""
    from .capture_auth import TOKEN_PATTERN
    value = _onepassword_field("WORKFLOWY_CAPTURE_TOKEN")
    if not TOKEN_PATTERN.fullmatch(value):
        raise CredentialError("1Password capture pairing key has an invalid format")
    return value


def _nonempty(value: str, source: str) -> str:
    value = value.strip()
    if not value:
        raise CredentialError(f"Workflowy API key from {source} is empty")
    return value


def _read_protected_file(path: Path, *, systemd_credential: bool = False) -> str:
    try:
        st = path.lstat()
    except FileNotFoundError as exc:
        raise CredentialError(f"Workflowy credential file is missing: {path}") from exc

    if stat.S_ISLNK(st.st_mode):
        raise CredentialError(f"Workflowy credential file must not be a symlink: {path}")
    if not stat.S_ISREG(st.st_mode):
        raise CredentialError(f"Workflowy credential path is not a regular file: {path}")
    allowed_owners = {os.getuid()}
    if systemd_credential:
        allowed_owners.add(0)
    if st.st_uid not in allowed_owners:
        raise CredentialError(f"Workflowy credential file has the wrong owner: {path}")
    mode = stat.S_IMODE(st.st_mode)
    if mode & 0o077:
        raise CredentialError(
            f"Workflowy credential file permissions expose group/other bits ({mode:04o}): {path}"
        )
    try:
        return _nonempty(path.read_text(encoding="utf-8"), str(path))
    except OSError as exc:
        raise CredentialError(f"Cannot read Workflowy credential file {path}: {exc}") from exc


def _systemd_credential() -> str | None:
    directory = os.environ.get("CREDENTIALS_DIRECTORY", "").strip()
    if not directory:
        return None
    path = Path(directory) / SYSTEMD_CREDENTIAL_NAME
    if not path.exists():
        return None
    return _read_protected_file(path, systemd_credential=True)


def _secret_service_lookup() -> str | None:
    try:
        proc = subprocess.run(
            ["secret-tool", "lookup", *SECRET_SERVICE_ATTRIBUTES],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=5,
        )
    except FileNotFoundError:
        return None
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CredentialError(f"Secret Service lookup failed: {exc.__class__.__name__}") from exc
    if proc.returncode != 0:
        return None
    return _nonempty(proc.stdout, "Secret Service")


def _environment(env_var: str) -> str | None:
    value = os.environ.get(env_var, "")
    return value.strip() or None


def load_api_key(
    *,
    secret_file: Path | str = DEFAULT_SECRET_FILE,
    env_var: str = "WORKFLOWY_API_KEY",
    provider: str | None = None,
    allow_env_fallback: bool = True,
) -> str:
    """Resolve the Workflowy API key through a context-appropriate provider.

    Auto uses the Fedora 1Password reader wherever installed. Elsewhere,
    explicit providers fail closed and the compatibility order stays intact.
    """

    selected = (provider or os.environ.get("WORKFLOWY_CREDENTIAL_PROVIDER") or "auto").strip().lower()
    if selected == "auto" and _onepassword_configured():
        selected = "1password"
    if selected not in PROVIDERS:
        raise CredentialError(
            f"Unsupported Workflowy credential provider {selected!r}; expected one of {', '.join(PROVIDERS)}"
        )

    legacy_path = Path(secret_file).expanduser()

    def resolve(name: str) -> str | None:
        if name == "1password":
            return _onepassword_credential()
        if name == "systemd":
            return _systemd_credential()
        if name == "secret-service":
            return _secret_service_lookup()
        if name == "env":
            return _environment(env_var) if allow_env_fallback else None
        if name == "legacy-file":
            if not legacy_path.exists():
                return None
            return _read_protected_file(legacy_path)
        raise AssertionError(name)

    if selected != "auto":
        value = resolve(selected)
        if value:
            return value
        raise CredentialError(f"Workflowy API key unavailable from provider: {selected}")

    for name in ("systemd", "secret-service", "legacy-file", "env"):
        value = resolve(name)
        if value:
            return value

    raise CredentialError(
        "Workflowy API key missing: configure a systemd credential, Secret Service entry, "
        f"{env_var}, or the legacy protected file {legacy_path}"
    )
