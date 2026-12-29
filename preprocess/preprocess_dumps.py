#!/usr/bin/env python3
"""Stage 1 entry point: read every dump once and write what Blender needs.

render_dumps.py runs this. By hand:
    python preprocess/preprocess_dumps.py --run-dir RUN --prefix run \\
        --bodies-dir OUT/bodies --spheres-dir OUT/spheres [--surface-dir OUT/surface]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from preprocess.build_spheres import SpheresBuilder  # noqa: E402
from preprocess.build_surface import SurfaceBuilder  # noqa: E402
from preprocess.read_dumps import dump_paths, inspect_run, read_run  # noqa: E402


def run(run_dir, prefix, bodies_dir, builders: list, *, encounter=None, max_frames=None) -> None:
    dumps = dump_paths(run_dir, prefix)
    if not dumps:
        raise FileNotFoundError(f"no {prefix}_NNNNN dumps in {run_dir}")
    info = inspect_run(dumps[0], encounter or "ephemeris")
    print(f"{len(dumps)} dump(s), {info.n_particles} particles, {info.n_sinks} sink(s)")
    if info.n_sinks == 1 and encounter is None:
        raise ValueError("the dumps hold exactly one sink. Pass --encounter hyperbola if it is Earth, "
                         "or --encounter ephemeris if it is the Sun")
    for dump in read_run(run_dir, prefix, info, bodies_dir, max_frames=max_frames):
        for b in builders:
            b.add(dump)
    for b in builders:
        print(f"wrote {b.finish()}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--prefix", required=True)
    p.add_argument("--bodies-dir", type=Path, required=True)
    p.add_argument("--spheres-dir", type=Path)
    p.add_argument("--surface-dir", type=Path)
    p.add_argument("--surface-method", choices=("sdf", "hull"), default="sdf")
    p.add_argument("--encounter", choices=("hyperbola", "ephemeris"))
    p.add_argument("--max-frames", type=int)
    a = p.parse_args(argv)
    builders = []
    if a.spheres_dir:
        builders.append(SpheresBuilder(a.spheres_dir, bodies_dir=a.bodies_dir))
    if a.surface_dir:
        builders.append(SurfaceBuilder(a.surface_dir, bodies_dir=a.bodies_dir, method=a.surface_method))
    if not builders:
        p.error("need --spheres-dir and/or --surface-dir")
    try:
        run(a.run_dir, a.prefix, a.bodies_dir, builders, encounter=a.encounter, max_frames=a.max_frames)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
