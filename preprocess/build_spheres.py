"""Sphere style: one points file per dump, for blender/draw_spheres.py.

Each particle keeps the same slot, size and orientation in every frame, plus the
curve data (smooth_motion.py) that --slowmo uses to move it between dumps.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from preprocess.constants import UNITS_PER_KM
from preprocess.path_utils import manifest_relpath
from preprocess.smooth_motion import right_handle_offsets


class SpheresBuilder:
    """Call add(dump) for each dump, then finish() to write the files."""

    def __init__(self, output_dir: Path, *, bodies_dir: Path) -> None:
        self.output_dir = Path(output_dir).resolve()
        self.bodies_dir = Path(bodies_dir).resolve()
        self.frames: list[tuple[np.ndarray, np.ndarray]] = []  # per dump: sorted ids, their positions
        self.first_seen: dict[int, tuple[np.float32, np.ndarray]] = {}  # id -> (radius, orientation)
        self._rng = np.random.default_rng(0)  # fixed seed: the same orientations on every run

    def add(self, dump) -> None:
        # A particle's size and random orientation are set when it first appears
        new = [j for j, pid in enumerate(dump.ids.tolist()) if pid not in self.first_seen]
        rots = self._rng.uniform(0.0, 2.0 * np.pi, size=(len(new), 3)).astype(np.float32)
        radius = dump.radius_km * UNITS_PER_KM
        for j, rot in zip(new, rots):
            self.first_seen[int(dump.ids[j])] = (np.float32(radius[j]), rot)
        # PHANTOM reorders particles between dumps. Sorting by id keeps each in the same
        # slot; otherwise colours and orientations would jump about.
        order = np.argsort(dump.ids, kind="stable")
        self.frames.append((dump.ids[order], (dump.pos_km * UNITS_PER_KM)[order].astype(np.float32)))

    def finish(self) -> Path:
        # One slot per particle that ever appears; present[k, j] = particle j is in dump k
        ids = np.unique(np.concatenate([i for i, _ in self.frames]))
        n_frames, n = len(self.frames), len(ids)
        frame_ids = [f"{k:05d}" for k in range(n_frames)]
        pos = np.zeros((n_frames, n, 3), dtype=np.float32)
        present = np.zeros((n_frames, n), dtype=bool)
        for k, (frame_particles, p) in enumerate(self.frames):
            cols = np.searchsorted(ids, frame_particles)
            pos[k, cols] = p
            present[k, cols] = True

        first = present.argmax(axis=0)
        last = n_frames - 1 - present[::-1].argmax(axis=0)
        gaps = present.sum(axis=0) != last - first + 1
        if gaps.any():
            j = int(np.flatnonzero(gaps)[0])
            missing = next(k for k in range(first[j], last[j]) if not present[k, j])
            raise ValueError(f"particle {ids[j]} is missing from dump number {missing}, but is in dumps "
                             "before and after it")

        # A particle that joins or leaves waits, undrawn, at its nearest known position
        var = np.flatnonzero((first > 0) | (last < n_frames - 1))
        if var.size:
            rows = np.clip(np.arange(n_frames)[:, None], first[var], last[var])
            pos[:, var] = pos[rows, var]
        # Curve handles, solved together for particles present over the same dumps
        handles = np.zeros_like(pos)
        for f, l in np.unique(np.stack([first, last], axis=1), axis=0):
            cols = np.flatnonzero((first == f) & (last == l))
            handles[f:l + 1, cols] = right_handle_offsets(pos[f:l + 1, cols]).astype(np.float32)

        radius = np.array([self.first_seen[int(i)][0] for i in ids], dtype=np.float32)
        rot = np.stack([self.first_seen[int(i)][1] for i in ids]).astype(np.float32)
        points_dir = self.output_dir / "points"
        points_dir.mkdir(parents=True, exist_ok=True)
        for k, fid in enumerate(frame_ids):
            np.savez_compressed(points_dir / f"{fid}.npz", pos=pos[k], radius=radius, rot=rot,
                                handle=handles[k], present=present[k])

        manifest = {
            "style": "spheres",
            "n_particles": n,
            "n_frames": n_frames,
            "frame_ids": frame_ids,
            "points_dir": "points",
            "bodies_dir": manifest_relpath(self.bodies_dir, self.output_dir),
        }
        path = self.output_dir / "manifest.json"
        path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return path
