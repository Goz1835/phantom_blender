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

from preprocess.build_spheres import InstanceBuilder  # noqa: E402
from preprocess.build_surface import CompositeBuilder  # noqa: E402
from preprocess.read_dumps import detect_flags, dump_paths, iter_grain_frames  # noqa: E402


def run(run_dir, prefix, bodies_dir, builders: dict, *, encounter=None, max_frames=None) -> None:
    dumps = dump_paths(run_dir, prefix)
    if not dumps:
        raise FileNotFoundError(f"no {prefix}_NNNNN dumps in {run_dir}")
    flags, n_sinks = detect_flags(dumps[0], encounter or "ephemeris")
    print(f"{len(dumps)} dump(s), {flags.np_apophis} particles, {n_sinks} sink(s)")
    if n_sinks == 1 and encounter is None:
        raise ValueError("the dumps hold exactly one sink. Pass --encounter hyperbola if it is Earth, "
                         "or --encounter ephemeris if it is the Sun")
    for _name, particles in iter_grain_frames(run_dir=run_dir, bodies_dir=bodies_dir, prefix=prefix,
                                              flags=flags, max_frames=max_frames):
        for b in builders.values():
            b.add(particles)
    for b in builders.values():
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
    names = {"sim_name": a.run_dir.resolve().name, "run_name": a.prefix}
    builders = {}
    if a.spheres_dir:
        builders["spheres"] = InstanceBuilder(a.spheres_dir, run_dir=a.run_dir, bodies_dir=a.bodies_dir, **names)
    if a.surface_dir:
        builders["surface"] = CompositeBuilder(a.surface_dir, run_dir=a.run_dir, bodies_dir=a.bodies_dir,
                                               envelope_method=a.surface_method, **names)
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
