#!/usr/bin/env python3
"""One-time setup: record where Blender and Python are, then check the install.

    python3 settings/setup_paths.py --blender ~/blender-5.2.6/blender --python ~/viz_venv/bin/python
    python3 settings/setup_paths.py --check
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import machine_paths as mp

ASSETS = (
    ("rock.blend", "rock texture; plain grey-brown rock without it"),
    ("starfield.exr", "starry sky; black without it"),
    ("earth.blend", "textured Earth; bare sphere without it"),
)
PREPROCESS_IMPORTS = ("numpy", "pandas", "scipy", "skimage", "sarracen")
_FIND_MISSING = ("import importlib.util,sys;"
                 "print(','.join(n for n in sys.argv[1:] if importlib.util.find_spec(n) is None))")
_BLENDER_PROBE = "import bpy; print('BLENDER_VERSION', bpy.app.version_string, flush=True); import pandas"


def _absolute(value: str) -> str:
    """Paths are stored absolute; a bare program name stays a PATH lookup."""
    if "/" not in value and "\\" not in value:
        return value
    return str(Path(value).expanduser().absolute())


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=300), ""
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)


def check() -> bool:
    cfg = mp.load()
    rows = []  # (item, ok, required, detail)
    exe = cfg["blender_exe"]
    found = mp.exe_available(exe)
    rows.append(("Blender", found, True, exe))
    if found:
        r, err = _run([exe, "--background", "--factory-startup", "--python-exit-code", "1",
                       "--python-expr", _BLENDER_PROBE])
        out = r.stdout if r else ""
        version = next((ln.split(None, 1)[1] for ln in out.splitlines() if ln.startswith("BLENDER_VERSION ")), "?")
        rows.append(("Blender version", version.startswith("5.2"), False, f"{version} (tested with 5.2.x)"))
        rows.append(("Blender has pandas", r is not None and r.returncode == 0, True,
                     "ok" if r is not None and r.returncode == 0 else err or "<blender folder>/5.2/python/bin/python3.13 -m pip install pandas"))
    py = cfg["preprocess_python"]
    found = mp.exe_available(py)
    rows.append(("Python", found, True, py))
    if found:
        r, err = _run([py, "-c", _FIND_MISSING, *PREPROCESS_IMPORTS])
        missing = r.stdout.strip() if r else err
        rows.append(("Python packages", not missing, True,
                     f"missing: {missing} (pip install -r requirements.txt)" if missing else "ok"))
    for name, why in ASSETS:
        rows.append((f"assets/{name}", (Path(cfg["assets_dir"]) / name).is_file(), False, why))
    rows.append(("Render device", True, True, cfg["cycles_device"]))
    for item, ok, required, detail in rows:
        print(f"{'OK  ' if ok else 'BAD ' if required else 'warn'}  {item:<22} {detail}")
    return all(ok for _, ok, required, _ in rows if required)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--blender", help="Blender 5.2 program")
    p.add_argument("--python", help="Python that has requirements.txt installed")
    p.add_argument("--assets", help="folder with rock.blend etc. (default: assets/ in the main folder)")
    p.add_argument("--device", choices=("gpu", "cpu"))
    p.add_argument("--check", action="store_true", help="test the install")
    a = p.parse_args()
    new = {"blender_exe": a.blender and _absolute(a.blender), "preprocess_python": a.python and _absolute(a.python),
           "assets_dir": a.assets and _absolute(a.assets), "cycles_device": a.device}
    new = {k: v for k, v in new.items() if v}
    try:
        if new:
            mp.config_file().write_text(json.dumps({**mp.read_file(), **new}, indent=1) + "\n", encoding="utf-8")
            print(f"wrote {mp.config_file()}")
        elif not a.check:
            p.print_help()
            return 0
        return 0 if not a.check or check() else 1
    except mp.ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
