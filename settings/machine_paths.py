"""Where Blender, Python and the optional assets live on this machine.

Order: environment variable > local_paths.json (written by setup_paths.py) >
the defaults below. Standard library only, because both ordinary Python and
Blender's own Python import it.
"""
import json
import os
import re
import shutil
import sys
from pathlib import Path

SETTINGS_DIR = Path(__file__).resolve().parent
REPO_DIR = SETTINGS_DIR.parent

_DEFAULTS = {
    "blender_exe": "blender",
    "preprocess_python": None,  # None = the python running render_dumps.py
    "assets_dir": None,         # None = assets/ in the main folder
    "cycles_device": "gpu",     # gpu | cpu
    "wsl_distro": "Ubuntu",     # only used when WSL starts a Windows blender.exe
}
KEYS = tuple(_DEFAULTS)
_ENV = {
    "blender_exe": "PHANTOM_BLENDER_EXE",
    "preprocess_python": "PHANTOM_BLENDER_PYTHON",
    "assets_dir": "PHANTOM_BLENDER_ASSETS",
    "cycles_device": "PHANTOM_BLENDER_DEVICE",
    "wsl_distro": "WSL_DISTRO_NAME",
}
_MNT_DRIVE_RE = re.compile(r"^/mnt/([a-zA-Z])(/.*)?$")


class ConfigError(ValueError):
    pass


def config_file() -> Path:
    return SETTINGS_DIR / "local_paths.json"


def read_file() -> dict:
    path = config_file()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ConfigError(f"{path}: not valid JSON ({exc})") from None
    if not isinstance(data, dict) or set(data) - set(KEYS):
        raise ConfigError(f"{path}: expected an object with keys from {list(KEYS)}")
    return data


def load() -> dict:
    cfg = dict(_DEFAULTS)
    cfg.update({k: v for k, v in read_file().items() if v})
    cfg.update({k: os.environ[var] for k, var in _ENV.items() if os.environ.get(var)})
    cfg["assets_dir"] = cfg["assets_dir"] or str(REPO_DIR / "assets")
    cfg["preprocess_python"] = cfg["preprocess_python"] or sys.executable
    if cfg["cycles_device"] not in ("gpu", "cpu"):
        raise ConfigError(f"cycles_device must be gpu or cpu, got {cfg['cycles_device']!r}")
    return cfg


def assets_dir() -> str:
    return load()["assets_dir"]


def blender_exe() -> str:
    return load()["blender_exe"]


def preprocess_python() -> str:
    return load()["preprocess_python"]


def cycles_device() -> str:
    return load()["cycles_device"]


def to_windows_path(p) -> str:
    r"""WSL path -> what a Windows program can open: C:/... or \\wsl.localhost\<distro>\..."""
    s = str(p)
    if not s.startswith("/"):
        return s
    m = _MNT_DRIVE_RE.match(s)
    if m:
        return f"{m.group(1).upper()}:{m.group(2) or '/'}"
    return "\\\\wsl.localhost\\" + load()["wsl_distro"] + s.replace("/", "\\")


def host_path(p) -> str:
    """A path as the current interpreter can open it (Blender for Windows needs the Windows form)."""
    return to_windows_path(p) if os.name == "nt" else str(p)


def tool_path(p, exe) -> str:
    """A path as the program ``exe`` can open it."""
    windows_exe = os.name != "nt" and str(exe).lower().endswith(".exe")
    return to_windows_path(p) if windows_exe else str(p)


def exe_available(exe) -> bool:
    return Path(exe).is_file() or shutil.which(str(exe)) is not None
