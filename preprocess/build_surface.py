"""Surface style: a mesh around the body plus loose particles, for blender/draw_surface.py."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.spatial import QhullError

from preprocess.constants import FRAGMENT_MIN_MASS_FRAC, MAX_LOOSE_PARTICLES, UNITS_PER_KM
from preprocess.fragments import mass_weighted_rg, split_fragments
from preprocess.path_utils import manifest_relpath
from preprocess.surface_mesh import build_surface


def _limit_loose(loose: np.ndarray, mass: np.ndarray, seed: int) -> np.ndarray:
    """Indices of the loose particles to draw: all, or a random MAX_LOOSE_PARTICLES favouring heavy ones."""
    idx = np.flatnonzero(loose)
    if len(idx) <= MAX_LOOSE_PARTICLES:
        return idx
    # Weighted sampling without replacement (Efraimidis-Spirakis), much faster than numpy's choice()
    rng = np.random.default_rng(seed)
    keys = np.log(rng.random(len(idx))) / np.maximum(mass[idx], np.finfo(np.float64).tiny)
    return idx[np.argpartition(keys, -MAX_LOOSE_PARTICLES)[-MAX_LOOSE_PARTICLES:]]


class SurfaceBuilder:
    """Call add(dump) for each dump, then finish()."""

    def __init__(self, output_dir: Path, *, bodies_dir: Path, method: str = "sdf") -> None:
        self.output_dir = Path(output_dir).resolve()
        self.bodies_dir = Path(bodies_dir).resolve()
        self.method = method
        self.frame_ids: list[str] = []
        self.first_size: float | None = None
        self.mesh_dir = self.output_dir / "meshes"        # one mesh per piece of the body
        self.loose_dir = self.output_dir / "loose"        # particles that broke away
        self.particle_dir = self.output_dir / "particles"  # every particle, to aim the camera
        for d in (self.mesh_dir, self.loose_dir, self.particle_dir):
            d.mkdir(parents=True, exist_ok=True)
            for old in d.glob("*.npz"):
                old.unlink()

    def add(self, dump) -> None:
        fid = f"{len(self.frame_ids):05d}"
        pos_vis = dump.pos_km * UNITS_PER_KM
        np.savez(self.particle_dir / f"{fid}.npz", pos=pos_vis)

        size = mass_weighted_rg(dump.pos_km, dump.mass)
        if self.first_size is None:
            self.first_size = size
        growth = size / self.first_size if self.first_size > 0.0 else 1.0
        pieces, loose = split_fragments(dump.pos_km, dump.mass, dump.vel, growth, FRAGMENT_MIN_MASS_FRAC)

        n_meshes = 0
        for piece in pieces:
            if piece.sum() < 4:
                continue
            try:
                verts, faces = build_surface(dump.pos_km[piece], dump.radius_km[piece], UNITS_PER_KM, self.method)
            except (ValueError, QhullError) as exc:
                # One odd-shaped piece shouldn't stop the whole run
                print(f"  WARNING [{dump.name}]: no surface for a piece of {piece.sum()} particles "
                      f"({type(exc).__name__})")
                continue
            np.savez_compressed(self.mesh_dir / f"{fid}_{n_meshes}.npz", verts=verts, faces=faces)
            n_meshes += 1

        drawn = _limit_loose(loose, dump.mass, seed=len(self.frame_ids))
        np.savez_compressed(self.loose_dir / f"{fid}.npz", pos=pos_vis[drawn].astype(np.float32),
                            radius=(dump.radius_km * UNITS_PER_KM)[drawn].astype(np.float32))
        self.frame_ids.append(fid)
        print(f"  [{dump.name}] {n_meshes} piece(s), {int(loose.sum())} loose particle(s), "
              f"size {growth:.3f} x the first dump")

    def finish(self) -> Path:
        manifest = {
            "style": "surface",
            "surface_method": self.method,
            "n_frames": len(self.frame_ids),
            "frame_ids": self.frame_ids,
            "bodies_dir": manifest_relpath(self.bodies_dir, self.output_dir),
        }
        path = self.output_dir / "manifest.json"
        path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return path
