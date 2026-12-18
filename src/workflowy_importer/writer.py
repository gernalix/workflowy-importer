"""One Fedora mutation lease shared by the API, capture and maintenance."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import threading

_local = threading.local()


@contextmanager
def writer():
    if getattr(_local, "held", False):
        yield
        return
    root = Path.home() / ".local/share/workflowy-writer"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise PermissionError("Invalid Workflowy writer directory")
    fd = os.open(root / "writer.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _local.held = True
        try:
            yield
        finally:
            _local.held = False
