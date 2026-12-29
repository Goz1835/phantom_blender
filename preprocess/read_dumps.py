"""Read PHANTOM dumps: one dump -> its particles + a table of bodies (Sun, Earth, ..., Apophis).

Works for SPH gas (type 1) and particle-DEM (type 2) dumps, with or without planets
(sink particles). ``inspect_run`` works out which from the first dump.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional, Union

import numpy as np

KM_IN_CM = 1.0e5

# The sinks are these bodies, in this order, when apophis_only = F
BODY_NAMES = [
    "Sun", "Mercury", "Venus", "Earth", "Moon",
    "Mars", "Jupiter", "Saturn", "Uranus", "Neptune",
]
# The smallest of them (the Moon) has a radius of 1737 km
SMALLEST_BODY_KM = 1.0


@dataclass(frozen=True)
class RunInfo:
    """What a run contains, from its first dump."""
    n_particles: int
    n_sinks: int
    encounter: str = "ephemeris"

    @property
    def min_particles(self) -> int:
        """Dumps with fewer particles than this are incomplete, and are skipped."""
        return max(10, self.n_particles - max(50, self.n_particles // 10))

    @property
    def body_names(self) -> list:
        # phantomflyby adds exactly one sink: Earth
        return ["Earth"] if self.encounter == "hyperbola" else BODY_NAMES


@dataclass
class Dump:
    """One dump. The arrays have a row per particle; positions are relative to the centre of mass."""
    name: str               # e.g. "run_00012"
    ids: np.ndarray         # follows a particle from dump to dump
    pos_km: np.ndarray      # (n, 3)
    vel: np.ndarray         # (n, 3), code units
    radius_km: np.ndarray   # drawn radius = the smoothing length h
    mass: np.ndarray        # code units
    bodies: object          # pandas table: planets, then Apophis


def split_types(result):
    """sarracen's read_phantom(separate_types="all") result -> (body particles, sinks), either may be None.

    Sinks are the only table without an itype column when there are several particle
    types. The body is the DEM type (2) if the dump has it, else the first type (gas).
    """
    if not isinstance(result, (list, tuple)):  # one particle type and no sinks
        return result, None
    parts = [d for i, d in enumerate(result) if i == 0 or "itype" in d.columns]
    sinks = result[-1] if len(result) > len(parts) else None
    dem = [d for d in parts if "itype" in d.columns and (d["itype"] == 2).any()]
    return (dem or parts)[0], sinks


def _read(path):
    import sarracen
    return split_types(sarracen.read_phantom(str(path), separate_types="all"))


def inspect_run(first_dump, encounter: str = "ephemeris") -> RunInfo:
    parts, sinks = _read(first_dump)
    return RunInfo(n_particles=len(parts), n_sinks=0 if sinks is None else len(sinks), encounter=encounter)


def live_particles(parts):
    """The body's particles, without accreted ones (h <= 0), and with a mass column ``m``."""
    keep = parts["h"].values > 0
    if "itype" in parts.columns:
        itype = parts["itype"].values
        keep &= itype == (2 if (itype == 2).any() else 1)
    p = parts[keep].copy()
    if "m" not in p.columns:
        # DEM type (2), else gas (1): SPH dumps hold only type 1
        mass = float(parts.params.get("massoftype_2", 0.0)) or float(parts.params.get("massoftype", 0.0))
        if not mass > 0.0:
            raise ValueError("no particle mass in the dump header (massoftype of types 1 and 2 are both 0)")
        p["m"] = np.full(len(p), mass)
    return p


def too_coarse(p) -> bool:
    """True when rounding in the stored positions rivals the particle size.

    PHANTOM's small dumps keep x, y, z in single precision: fine for a body at the
    origin, but good to only ~10 km at 1 au, so the asteroid would be scrambled.
    """
    step = max(float(np.spacing(np.abs(p[c].values).max())) for c in "xyz")
    return step > 0.1 * float(p["h"].median())


def dump_paths(run_dir, prefix: str) -> list:
    """Dumps named <prefix>_NNNNN, in order."""
    pattern = re.compile(re.escape(prefix) + r"_\d{5,}")
    return sorted(str(p) for p in Path(run_dir).iterdir() if pattern.fullmatch(p.name))


def read_dump(path, info: RunInfo, *, min_particles: Optional[int] = None) -> Union[Dump, str]:
    """One dump, or a message saying why it was skipped. Read errors raise."""
    import pandas as pd

    name = Path(path).name
    parts, sinks = _read(path)
    p = live_particles(parts)
    if len(p) < max(2, info.min_particles if min_particles is None else min_particles):
        return f"  [{name}] SKIPPED: only {len(p)} particles"
    if too_coarse(p):
        return (f"  [{name}] SKIPPED: small dump whose single-precision positions are too coarse this far "
                "from the origin. Set nfulldump = 1 in the .in file so every dump is a full one")

    params = parts.params
    to_km = float(params.get("udist", 1.0)) / KM_IN_CM
    if params.get("utime") is None:
        print(f"  WARNING [{name}]: no time unit in the dump, so Earth may face the wrong way")
    time_s = float(params.get("time", 0.0)) * float(params.get("utime") or 1.0)

    mass = p["m"].sum()
    centre = [(p[c] * p["m"]).sum() / mass for c in "xyz"]
    apophis = pd.DataFrame([{"name": "Apophis", "time_s": time_s, "x_km": centre[0] * to_km,
                             "y_km": centre[1] * to_km, "z_km": centre[2] * to_km, "m": float(mass)}])
    bodies = [apophis]
    if sinks is not None and len(sinks):
        # PHANTOM stores a planet's radius in h
        if (sinks["h"].values * to_km).min() < SMALLEST_BODY_KM:
            print(f"  WARNING [{name}]: a sink is under {SMALLEST_BODY_KM:g} km across, so it isn't a planet. "
                  "Runs that model the asteroid itself with sinks aren't supported")
        extra = [f"sink{i + 1}" for i in range(len(info.body_names), len(sinks))]
        bodies.insert(0, pd.DataFrame({
            "name": (info.body_names + extra)[:len(sinks)], "time_s": time_s, "x_km": sinks["x"].values * to_km,
            "y_km": sinks["y"].values * to_km, "z_km": sinks["z"].values * to_km, "m": sinks["m"].values}))

    has_velocity = all(c in p.columns for c in ("vx", "vy", "vz"))
    return Dump(
        name=name,
        ids=(p["iorig"].values if "iorig" in p.columns else np.arange(len(p))).astype(np.int64),
        pos_km=np.column_stack([(p[c].values - centre[i]) * to_km for i, c in enumerate("xyz")]).astype(np.float64),
        vel=(np.nan_to_num(p[["vx", "vy", "vz"]].to_numpy(np.float64)) if has_velocity else np.zeros((len(p), 3))),
        radius_km=(p["h"].values * to_km).astype(np.float64),
        mass=p["m"].values.astype(np.float64),
        bodies=pd.concat(bodies, ignore_index=True),
    )


def read_run(run_dir, prefix: str, info: RunInfo, bodies_dir, *, max_frames: Optional[int] = None) -> Iterator[Dump]:
    """Every usable dump in order, one in memory at a time.

    Each dump's bodies table is written to ``bodies_dir`` for Blender. Old CSVs there
    are cleared first, since Blender pairs bodies with frames by sorted position.
    """
    bodies_dir = Path(bodies_dir)
    bodies_dir.mkdir(parents=True, exist_ok=True)
    for old in bodies_dir.glob("*.csv"):
        old.unlink()
    n = 0
    for path in dump_paths(run_dir, prefix):
        try:
            dump = read_dump(path, info)
        except Exception as exc:  # one damaged dump shouldn't lose the rest
            dump = f"  [{Path(path).name}] SKIPPED: could not be read ({exc})"
        if isinstance(dump, str):
            print(dump)
            continue
        dump.bodies.to_csv(bodies_dir / f"{dump.name}.csv", index=False, lineterminator="\n")
        yield dump
        n += 1
        if max_frames is not None and n >= max_frames:
            return
    if n == 0:
        raise FileNotFoundError(f"No usable dumps ({prefix}_NNNNN) in {run_dir}")
