import os

OWNER_UID = int(os.environ.get("OWNER_UID") or 1000)
OWNER_GID = int(os.environ.get("OWNER_GID") or OWNER_UID)


def drop_privileges(*mount_points):
    if os.geteuid() != 0:
        return
    for path in mount_points:
        try:
            os.lchown(path, OWNER_UID, OWNER_GID)
        except OSError:
            pass
    os.setgroups([])
    os.setgid(OWNER_GID)
    os.setuid(OWNER_UID)
    if os.geteuid() == 0 or OWNER_UID == 0:
        raise SystemExit("Refusing to run as root: set UID/GID to a regular user")


def require_writable(path):
    os.makedirs(path, exist_ok=True)
    if not os.access(path, os.W_OK):
        raise SystemExit(f"Folder is not writable: {path}")


def open_new_file(path, binary=False):
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
    fd = os.open(path, flags, 0o644)
    return os.fdopen(fd, "wb" if binary else "w", **({} if binary else {"encoding": "utf-8"}))
