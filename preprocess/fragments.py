"""Surface style: tell the main body and its large pieces from loose particles.

Particles closer than a linking length are "friends"; connected friends form a cluster
(friends-of-friends). Velocities are used too: a particle moving fast enough to escape is loose.
"""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

from preprocess.constants import INTACT_SIZE_RATIO, LINK_FACTOR_INIT, LINK_FACTOR_MAX, MIN_CLUSTER_FRAC


def mass_weighted_rg(pos: np.ndarray, mass: np.ndarray) -> float:
    """Mass-weighted radius of gyration."""
    m_tot = float(mass.sum())
    if m_tot <= 0.0:
        return float("nan")
    rcom = (pos * mass[:, None]).sum(axis=0) / m_tot
    dr = pos - rcom
    r2 = (dr * dr).sum(axis=1)
    return math.sqrt(float((mass * r2).sum()) / m_tot)


def fof_cluster_labels(b_pos: np.ndarray, link_factor: float) -> np.ndarray:
    """Return cluster label (0…K-1) per particle at a fixed link factor."""
    n = len(b_pos)
    if n < 2:
        return np.zeros(n, dtype=np.int32)

    tree = cKDTree(b_pos)
    dists, _ = tree.query(b_pos, k=2, workers=-1)
    nn_dist = dists[:, 1]
    link_length = link_factor * float(np.median(nn_dist))

    pairs = tree.query_pairs(link_length, output_type="ndarray")
    if len(pairs) == 0:
        return np.arange(n, dtype=np.int32)

    rows = np.concatenate((pairs[:, 0], pairs[:, 1]))
    cols = np.concatenate((pairs[:, 1], pairs[:, 0]))
    data = np.ones(len(rows), dtype=np.uint8)
    graph = csr_matrix((data, (rows, cols)), shape=(n, n))
    _, labels = connected_components(graph, directed=False)
    return labels.astype(np.int32, copy=False)


def fof_cluster_labels_adaptive(b_pos: np.ndarray) -> np.ndarray:
    """Cluster labels, widening the linking length until the largest cluster is substantial."""
    n = len(b_pos)
    if n < 2:
        return np.zeros(n, dtype=np.int32)
    min_count = max(2, int(math.ceil(MIN_CLUSTER_FRAC * n)))
    link_factor = LINK_FACTOR_INIT
    labels = fof_cluster_labels(b_pos, link_factor)
    largest_count = int(np.bincount(labels).max()) if labels.size else 0
    while largest_count < min_count and link_factor < LINK_FACTOR_MAX:
        link_factor = min(link_factor * 2.0, LINK_FACTOR_MAX)
        labels = fof_cluster_labels(b_pos, link_factor)
        largest_count = int(np.bincount(labels).max())
    return labels


def significant_fragment_masks(
    labels: np.ndarray,
    mass: np.ndarray,
    min_mass_frac: float,
    *,
    rg_ratio: Optional[float] = None,
) -> List[np.ndarray]:
    """Return boolean masks for clusters with mass fraction >= threshold."""
    n = len(mass)
    if n == 0:
        return []
    if rg_ratio is not None and rg_ratio < INTACT_SIZE_RATIO:
        return [np.ones(n, dtype=bool)]

    m_tot = float(mass.sum())
    if m_tot <= 0.0:
        return [np.ones(n, dtype=bool)]

    masks: List[np.ndarray] = []
    for label in np.unique(labels):
        mask = labels == label
        if float(mass[mask].sum()) / m_tot >= min_mass_frac:
            masks.append(mask)
    return masks


def high_energy_mask_in_cluster(
    pos: np.ndarray,
    mass: np.ndarray,
    vel: np.ndarray,
    cluster_mask: np.ndarray,
) -> np.ndarray:
    """Particles in cluster with positive specific energy in the cluster CoM frame.

    ``eps = 0.5 v^2 - G M / r`` with G = 1, so ``pos``, ``mass`` and ``vel``
    must all be in PHANTOM code units. For these runs udist = 1 km, so the
    ``pos_km`` is already in code units.
    """
    out = np.zeros(len(pos), dtype=bool)
    if not cluster_mask.any():
        return out

    m_main = float(mass[cluster_mask].sum())
    if m_main <= 0.0:
        return out

    main_pos = pos[cluster_mask]
    main_vel = vel[cluster_mask]
    main_mass = mass[cluster_mask]

    rcom = (main_pos * main_mass[:, None]).sum(axis=0) / m_main
    vcom = (main_vel * main_mass[:, None]).sum(axis=0) / m_main
    dr = main_pos - rcom
    dv = main_vel - vcom
    r = np.linalg.norm(dr, axis=1)
    v2 = (dv * dv).sum(axis=1)
    safe_r = np.where(r > 0.0, r, 1.0)
    eps = np.where(r > 0.0, 0.5 * v2 - m_main / safe_r, -1.0)
    local = eps > 0.0
    out[np.where(cluster_mask)[0][local]] = True
    return out


def split_fragments(
    pos: np.ndarray,
    mass: np.ndarray,
    vel: np.ndarray,
    rg_ratio: float,
    min_mass_frac: float,
) -> Tuple[List[np.ndarray], np.ndarray]:
    """(a mask per large piece, a mask of loose particles).
    """
    n = len(mass)
    if n == 0:
        return [], np.array([], dtype=bool)

    if rg_ratio < INTACT_SIZE_RATIO:
        all_mask = np.ones(n, dtype=bool)
        energy = high_energy_mask_in_cluster(pos, mass, vel, all_mask)
        fragment_masks = [all_mask & ~energy] if (all_mask & ~energy).any() else [all_mask]
        return fragment_masks, energy

    labels = fof_cluster_labels_adaptive(pos)
    sig_masks = significant_fragment_masks(labels, mass, min_mass_frac, rg_ratio=rg_ratio)
    loose = np.zeros(n, dtype=bool)
    fragment_masks: List[np.ndarray] = []

    kept_labels = set()
    for mask in sig_masks:
        label_ids = np.unique(labels[mask])
        kept_labels.update(int(x) for x in label_ids)
        energy = high_energy_mask_in_cluster(pos, mass, vel, mask)
        bound = mask & ~energy
        if bound.any():
            fragment_masks.append(bound)
        loose |= energy

    small_cluster = ~np.isin(labels, list(kept_labels))
    loose |= small_cluster

    if not fragment_masks:
        fragment_masks = sig_masks

    return fragment_masks, loose
