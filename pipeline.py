"""Starts the two stages as separate programs and reports what happened.

They are separate because reading dumps needs ordinary Python (sarracen, scipy)
and drawing needs Blender's own Python (bpy).
"""
import subprocess
import time
from collections import deque
from pathlib import Path

import machine_paths as mp

REPO_DIR = Path(__file__).resolve().parent
PREPROCESS = REPO_DIR / "preprocess" / "preprocess_dumps.py"
RENDER = REPO_DIR / "blender" / "render_headless.py"

# style name -> what render_headless.py and the manifests call it
VIZ_PATH = {"spheres": "instance", "surface": "composite"}
# render.log line -> the optional asset the render went without
_ASSET_WARNINGS = {"rock.blend not found": "rock.blend", "starfield.exr": "starfield.exr",
                   "EARTH_MODEL_PATH not found": "earth.blend"}


class StageError(RuntimeError):
    pass


def _run_logged(cmd, log_path: Path) -> None:
    """Run a program, saving its output to log_path. Raises StageError with the end of the log."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    tail = deque(maxlen=25)
    with open(log_path, "w", encoding="utf-8") as log:
        try:
            proc = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, errors="replace")
        except OSError as exc:
            raise StageError(f"could not start {cmd[0]}: {exc}") from exc
        with proc:
            for line in proc.stdout:
                log.write(line)
                log.flush()
                tail.append(line)
    if proc.returncode != 0:
        raise StageError(f"{''.join(tail)}\nfailed; full log: {log_path}")


def preprocess(run_dir: Path, prefix: str, work_dir: Path, styles, *, surface_method, encounter=None,
               max_frames=None) -> dict:
    """Stage 1. Returns {style: manifest.json}."""
    python = mp.preprocess_python()
    path = lambda p: mp.tool_path(p, python)  # noqa: E731
    cmd = [python, "-u", path(PREPROCESS), "--run-dir", path(run_dir), "--prefix", prefix,
           "--bodies-dir", path(work_dir / "bodies"), "--surface-method", surface_method]
    for style in styles:
        cmd += [f"--{style}-dir", path(work_dir / style)]
    if encounter:
        cmd += ["--encounter", encounter]
    if max_frames:
        cmd += ["--max-frames", max_frames]
    log = work_dir / "preprocess.log"
    _run_logged(cmd, log)
    for line in log.read_text(encoding="utf-8").splitlines():
        if "skip" in line.lower() or "warning" in line.lower() or " dump(s), " in line:
            print("  " + line.strip(), flush=True)
    return {style: work_dir / style / "manifest.json" for style in styles}


def render(style: str, manifest: Path, out_dir: Path, *, resolution, samples, fps, camera, fov, slowmo,
           video, max_frames=None, resume=False, sun_glare=True) -> str:
    """Stage 2 for one style and camera. Returns a one-line summary."""
    blender = mp.blender_exe()
    path = lambda p: mp.tool_path(p, blender)  # noqa: E731
    cmd = [blender, "--background", "--python", path(RENDER), "--",
           "--viz-path", VIZ_PATH[style], "--manifest", path(manifest), "--output-dir", path(out_dir),
           "--resolution", resolution, "--samples", samples, "--fps", fps, "--camera-mode", camera,
           "--camera-fov", fov, "--slowmo", slowmo, "--device", mp.cycles_device()]
    if max_frames:
        cmd += ["--max-frames", max_frames]
    if video:
        cmd.append("--encode-video")
    if resume:
        cmd.append("--resume")
    if not sun_glare:
        cmd.append("--no-sun-glare")
    start = time.monotonic()
    log = out_dir / "render.log"
    _run_logged(cmd, log)
    n = len(list(out_dir.glob("frame_*.png")))
    if n == 0:
        raise StageError(f"no frames were written; full log: {log}")
    text = log.read_text(encoding="utf-8", errors="replace")
    missing = [name for marker, name in _ASSET_WARNINGS.items()
               if any(marker in ln and "not found" in ln for ln in text.splitlines())]
    note = f" (plain look: no {', '.join(missing)} in assets/)" if missing else ""
    return f"{n} frame(s) in {time.monotonic() - start:.0f} s{note}"
