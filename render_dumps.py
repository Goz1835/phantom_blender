#!/usr/bin/env python3
"""Render a folder of PHANTOM dumps in Blender.

    python3 render_dumps.py RUN_DIR --preview          # 2 quick frames, to check framing
    python3 render_dumps.py RUN_DIR --slowmo 8 --video # the real thing

Results go to RUN_DIR/blender_rendering/. The dumps are only read, never changed.
See README.md for examples, including Earth flybys.
"""
import argparse
import re
import sys
from pathlib import Path

import look
import machine_paths
import pipeline

STYLES = ("spheres", "surface")
CAMERAS = ("auto", "body_only", "earth_fixed", "earth_chase")


def find_prefix(run_dir: Path) -> str:
    """'run' for run_00000, run_00001, ... when the folder holds one set of dumps."""
    names = (re.fullmatch(r"(.+)_\d{5,}", p.name) for p in run_dir.iterdir() if p.is_file())
    prefixes = sorted({m.group(1) for m in names if m})
    if not prefixes:
        sys.exit(f"no PHANTOM dumps (NAME_00000, NAME_00001, ...) in {run_dir}")
    if len(prefixes) > 1:
        sys.exit(f"several sets of dumps in {run_dir}: {', '.join(prefixes)}. Choose one with --prefix")
    return prefixes[0]


def output_name(prefix, style, camera, fov, slowmo, preview) -> str:
    """A folder per combination of settings, so different renders never mix."""
    parts = [prefix, style]
    if camera != "auto":
        parts.append(camera)
    if fov != look.CAMERA_FOV:
        parts.append(f"fov{fov:g}")
    if slowmo > 1:
        parts.append(f"slowmo{slowmo}")
    if preview:
        parts.append("preview")
    return "_".join(parts)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_dir", type=Path, help="folder holding the dumps")
    p.add_argument("--prefix", help="dump name before _00000 (found automatically if there is only one)")
    p.add_argument("--out", type=Path, help="output folder (default: RUN_DIR/blender_rendering)")
    p.add_argument("--preview", action="store_true", help="2 small, low-quality frames")
    style = p.add_argument_group("look")
    style.add_argument("--style", nargs="+", choices=STYLES, default=["spheres"],
                       help="spheres: one per particle. surface: a mesh around the body")
    style.add_argument("--camera", nargs="+", choices=CAMERAS, default=["auto"],
                       type=lambda name: "body_only" if name == "grain_only" else name,  # its old name
                       help="auto follows the body. earth_fixed and earth_chase need Earth in the dumps")
    style.add_argument("--fov", type=float, default=look.CAMERA_FOV, help="field of view in degrees; smaller zooms in")
    style.add_argument("--surface-method", choices=("sdf", "hull"), default="sdf",
                       help="sdf follows the shape; hull is a smooth outer shell with no dents")
    style.add_argument("--no-sun-glare", dest="sun_glare", action="store_false")
    video = p.add_argument_group("video")
    video.add_argument("--video", action="store_true", help="also make animation.mp4")
    video.add_argument("--slowmo", type=int, default=1,
                       help="spheres only: frames per dump. In-between frames are interpolated, not simulated")
    video.add_argument("--fps", type=int, default=24)
    video.add_argument("--resolution", default="1920x1080")
    video.add_argument("--samples", type=int, default=124, help="higher is cleaner and slower")
    video.add_argument("--max-frames", type=int, help="stop after this many frames")
    video.add_argument("--resume", action="store_true", help="keep finished frames and render the rest")
    p.add_argument("--encounter", choices=("hyperbola", "ephemeris"),
                   help="only for dumps with exactly one sink: hyperbola if it is Earth, ephemeris if it is the Sun")
    a = p.parse_args(argv)
    if a.slowmo < 1 or not 1 <= a.fov <= 150:
        p.error("--slowmo must be at least 1 and --fov between 1 and 150")
    if a.slowmo > 1 and "spheres" not in a.style:
        p.error("--slowmo only works with --style spheres")
    if a.preview:
        a.resolution, a.samples, a.max_frames = "960x540", 32, a.max_frames or 2
    return a


def main(argv=None) -> int:
    a = parse_args(argv)
    run_dir = a.run_dir.expanduser().resolve()
    if not run_dir.is_dir():
        sys.exit(f"no such folder: {run_dir}")
    if not machine_paths.exe_available(machine_paths.blender_exe()):
        sys.exit(f"Blender not found at {machine_paths.blender_exe()}; run setup_paths.py --blender PATH")
    prefix = a.prefix or find_prefix(run_dir)
    out = a.out.expanduser().resolve() if a.out else run_dir / "blender_rendering"
    work = out / "_intermediate" / (prefix + ("_preview" if a.preview else ""))

    print(f"Stage 1: reading {prefix}_* dumps", flush=True)
    try:
        manifests = pipeline.preprocess(run_dir, prefix, work, a.style, surface_method=a.surface_method,
                                        encounter=a.encounter, max_frames=a.max_frames)
    except pipeline.StageError as exc:
        print(exc, file=sys.stderr)
        return 1
    ok = True
    for style in a.style:
        slowmo = a.slowmo if style == "spheres" else 1
        for camera in a.camera:
            target = out / output_name(prefix, style, camera, a.fov, slowmo, a.preview)
            print(f"Stage 2: rendering {target}", flush=True)
            try:
                print("  " + pipeline.render(
                    style, manifests[style], target, resolution=a.resolution, samples=a.samples, fps=a.fps,
                    camera=camera, fov=a.fov, slowmo=slowmo, video=a.video, max_frames=a.max_frames,
                    resume=a.resume, sun_glare=a.sun_glare), flush=True)
            except pipeline.StageError as exc:
                print(f"  FAILED: {exc}", file=sys.stderr)
                ok = False
    print("Done" if ok else "Finished with errors")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
