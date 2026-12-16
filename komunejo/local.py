import os
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


def user_dir(*, state=False):
    if root := os.environ.get("XDG_STATE_HOME" if state else "XDG_CONFIG_HOME"):
        return Path(root) / "komunejo"
    home = Path.home()
    if sys.platform == "win32":
        env = "LOCALAPPDATA" if state else "APPDATA"
        default = home / "AppData" / ("Local" if state else "Roaming")
        return Path(os.environ.get(env) or default) / "Komunejo"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Komunejo"
    return home / (".local/state" if state else ".config") / "komunejo"


@contextmanager
def atomic_text(path):
    stream = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            yield stream
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
