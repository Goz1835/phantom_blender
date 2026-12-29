"""Run with: ~/viz_venv/bin/python -m pytest tests   (add -m "not blender" to skip the Blender renders)"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
import machine_paths  # noqa: E402
import render_dumps  # noqa: E402
from preprocess import preprocess_dumps, read_dumps  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
SPH = FIX / "sph_solar_system"       # 995 gas particles + Sun..Neptune; 00001 and 00002 are small dumps
FLYBY = FIX / "dem_flyby_earth_only"  # 391 DEM particles, Earth is the only sink
KEEP_FLAGS = read_dumps.SetupFlags(np_apophis=4, use_dem=True, use_dem_as_sinks=False)


def preprocess(run, prefix, out, *extra):
    return preprocess_dumps.main(["--run-dir", str(run), "--prefix", prefix, "--bodies-dir", str(out / "bodies"),
                                  "--spheres-dir", str(out / "spheres"), "--surface-dir", str(out / "surface"),
                                  *extra])


def fake_dump(monkeypatch, *tables, **params):
    import sarracen
    base = {"massoftype": 2.0, "massoftype_2": 0.0, "udist": 1e5, "utime": 1.0, "time": 0.0, **params}
    out = [sarracen.SarracenDataFrame(t, params=base) for t in tables]
    monkeypatch.setattr(sarracen, "read_phantom", lambda *a, **k: out[0] if len(out) == 1 else out)


def particles(itype=None):
    x = np.array([99.0, 101.0, 100.0, 100.0])
    d = {"x": x, "y": x - 100, "z": np.zeros(4), "h": np.full(4, 0.05), "iorig": np.arange(1, 5)}
    return {**d, "itype": np.full(4, itype)} if itype else d


# ---- reading dumps

def test_gas_dump_is_centred(monkeypatch):
    fake_dump(monkeypatch, particles())
    f = read_dumps.frame_from_dump("run_00000", KEEP_FLAGS, min_dem_grains=1)
    np.testing.assert_allclose(f.grains["x_rel_km"], [-1, 1, 0, 0])
    assert f.grains["m"].tolist() == [2.0] * 4


def test_no_mass_is_an_error(monkeypatch):
    fake_dump(monkeypatch, particles(), massoftype=0.0)
    with pytest.raises(ValueError, match="particle mass"):
        read_dumps.frame_from_dump("run_00000", KEEP_FLAGS, min_dem_grains=1)


def test_gas_and_dust_without_sinks(monkeypatch):
    # dust must not be mistaken for planets, and the gas must not be filtered out
    fake_dump(monkeypatch, particles(1), particles(7))
    flags, n_sinks = read_dumps.detect_flags("run_00000")
    assert (flags.np_apophis, flags.apophis_only, n_sinks) == (4, True, 0)
    assert read_dumps.frame_from_dump("run_00000", flags, min_dem_grains=1).n_dem == 4


def test_sph_run_with_planets_skips_coarse_small_dumps(tmp_path, capsys):
    assert preprocess(SPH, "sph", tmp_path) == 0
    assert capsys.readouterr().out.count("SKIPPED: small dump") == 2
    m = json.loads((tmp_path / "spheres/manifest.json").read_text())
    assert (m["n_frames"], m["n_points"]) == (2, 995)
    pos = np.load(tmp_path / "spheres/points/00001.npz")["pos"]
    assert np.isfinite(pos).all() and 20 < np.abs(pos).max() < 60  # ~0.7 km body, 50 units per km
    names = list(pd.read_csv(tmp_path / "bodies/sph_00000.csv")["name"])
    assert names[:5] == ["Sun", "Mercury", "Venus", "Earth", "Moon"] and names[-1] == "Apophis"


def test_one_sink_must_be_identified(tmp_path, capsys):
    assert preprocess(FLYBY, "sobol", tmp_path) == 1
    assert "--encounter hyperbola" in capsys.readouterr().out
    assert preprocess(FLYBY, "sobol", tmp_path, "--encounter", "hyperbola") == 0
    assert list(pd.read_csv(tmp_path / "bodies/sobol_00000.csv")["name"]) == ["Earth", "Apophis"]


# ---- command line

def test_prefix_is_found(tmp_path):
    for n in ("spin_run_00000", "spin_run_00001", "spin_run01.ev", "spin_run.in"):
        (tmp_path / n).touch()
    assert render_dumps.find_prefix(tmp_path) == "spin_run"
    (tmp_path / "other_00000").touch()
    with pytest.raises(SystemExit, match="--prefix"):
        render_dumps.find_prefix(tmp_path)


# ---- every style and camera, for real (tiny frames)

@pytest.mark.blender
@pytest.mark.skipif(not machine_paths.exe_available(machine_paths.blender_exe()), reason="Blender not set up")
@pytest.mark.parametrize("run, extra", [
    (SPH, ["--style", "spheres", "surface", "--slowmo", "2", "--video"]),
    (SPH, ["--style", "surface", "--surface-method", "hull"]),
    (SPH, ["--camera", "grain_only", "earth_fixed", "earth_chase"]),
    (FLYBY, ["--encounter", "hyperbola", "--style", "spheres", "surface", "--camera", "auto", "earth_chase"]),
], ids=["spheres+surface", "surface-hull", "earth-cameras", "hyperbola"])
def test_render(run, extra, tmp_path):
    r = subprocess.run([sys.executable, str(REPO / "render_dumps.py"), str(run), "--out", str(tmp_path),
                        "--resolution", "320x180", "--samples", "4", *extra], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    n_styles = 2 if "surface" in extra and "spheres" in extra else 1
    n_cameras = {"earth-cameras": 3}.get("earth-cameras" if "earth_fixed" in extra else "", 2 if "auto" in extra else 1)
    folders = [d for d in tmp_path.iterdir() if d.name != "_intermediate"]
    assert len(folders) == n_styles * n_cameras
    assert all(list(d.glob("frame_*.png")) for d in folders)
    if "--video" in extra:
        assert all((d / "animation.mp4").stat().st_size > 0 for d in folders)
