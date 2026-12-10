import os

OWNER_UID = os.environ.get("OWNER_UID", "")
OWNER_GID = os.environ.get("OWNER_GID", "")


def fix_owner(path):
    if os.geteuid() != 0 or not OWNER_UID:
        return
    os.chown(path, int(OWNER_UID), int(OWNER_GID or OWNER_UID))


def prepare_dir(path):
    os.makedirs(path, exist_ok=True)
    fix_owner(path)
    if not os.access(path, os.W_OK):
        raise SystemExit(f"Folder is not writable: {path}")
