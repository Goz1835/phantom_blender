# Where each file came from

Copied on 29 December 2026 from two repositories, both under the GitHub account `TOADSILIKETHEM` (the `sobol` commits are by Max Boyle):

- **sobol**: https://github.com/TOADSILIKETHEM/sobol, commit `baeeafa`
- **HonoursWin**: https://github.com/TOADSILIKETHEM/HonoursWin, commit `983d685`, plus the uncommitted type 1 particle mass fix in `~/Code`

Neither repository has a licence file, so check with the author before publishing or redistributing this code.

"Tidied" means renamed imports, updated comments and unused options removed. The calculations and drawing are unchanged.

## Code

| File here | Original | Changes |
|---|---|---|
| `render_dumps.py` | sobol `render_dumps.py` | **Rewritten.** Finds the dump name itself; reads dumps in place instead of through renamed copies; saves into the run folder |
| `pipeline.py` | sobol `tui_sim_render.py` | **Rewritten** from the parts that start each stage. The terminal app and simulation code are gone |
| `machine_paths.py` | HonoursWin `honours_paths.py` | Shortened. Default paths for the author's laptop removed |
| `setup_paths.py` | sobol `setup_paths.py` | Shortened to match |
| `preprocess/preprocess_dumps.py` | HonoursWin `viz/viz_preprocess_dump.py` | **Partly rewritten.** Detects particles and planets from the first dump |
| `preprocess/read_dumps.py` | HonoursWin `viz/dump_frames.py` | **Fixed**, see below. Reading `sobol.setup` and `.npz` inputs removed |
| `preprocess/build_spheres.py` | HonoursWin `viz/viz_preprocess_grains_instance.py` | Tidied; standalone command removed |
| `preprocess/build_surface.py` | HonoursWin `viz/viz_preprocess.py` | Tidied; standalone command removed |
| `preprocess/smooth_motion.py` | HonoursWin `viz/fcurve_handles.py` | Tidied |
| `preprocess/fragments.py` | HonoursWin `viz/dem_fof.py` | Tidied |
| `preprocess/surface_mesh.py` | HonoursWin `viz/envelope.py` | Tidied |
| `preprocess/constants.py` | HonoursWin `viz/constants.py` | None |
| `preprocess/path_utils.py` | HonoursWin `viz/path_utils.py` | None |
| `blender/render_headless.py` | HonoursWin `BlenderConvert/DEMHeadlessRender.py` | Tidied; simpler asset names; parts for a removed style dropped |
| `blender/draw_spheres.py` | HonoursWin `BlenderConvert/DEMBulkInstanceBlender.py` | Tidied |
| `blender/draw_surface.py` | HonoursWin `BlenderConvert/DEMBulkVizBlender.py` | Tidied |
| `blender/scene_setup.py` | HonoursWin `BlenderConvert/DEMCinematicSetup.py` | Tidied |
| `blender/geometry_nodes.py` | HonoursWin `BlenderConvert/P0_InstancingSpike.py` | Only the 2 functions used, out of 909 lines |
| `blender/camera_framing.py` | HonoursWin `viz/camera_framing.py` | Tidied |
| `blender/earth_orientation.py` | HonoursWin `BlenderConvert/earth_orientation.py` | Tidied |
| `blender/sun_geometry.py` | HonoursWin `BlenderConvert/sun_geometry.py` | Tidied |
| `blender/sun_flare_psf.py` | HonoursWin `BlenderConvert/sun_flare_psf.py` | Tidied |
| `requirements.txt` | HonoursWin `requirements-preprocess.txt` | Added pytest |

New here: `README.md`, `assets/README.md`, `docs/`, `tests/test_rendering.py`, `pytest.ini`, `preprocess/__init__.py`, `.gitignore`.

## Test dumps

| Folder in `tests/fixtures/` | Origin |
|---|---|
| `sph_solar_system/` | Made on 29 December 2026 with this machine's PHANTOM: SPH Apophis with planets, 995 particles, 30 minutes |
| `dem_flyby_earth_only/` | sobol `tests/fixtures/particle_flyby_np300/`, first 4 dumps |

## Fixes made in `read_dumps.py`

The original was written for DEM runs. These problems affected SPH dumps:

1. **Zero mass:** it always used the DEM particle mass, which is 0 in SPH dumps, making every position invalid. It now uses the SPH mass when there is no DEM mass.
2. **Several particle types:** with gas and dust but no planets, dust would be read as planets and the gas ignored.
3. **Small dumps far from the origin:** positions too coarse to resolve Apophis were drawn as if valid. These are now skipped with a message.

## Checked against the original

On the 12_27_apophis run, all 19 particle files are identical to the original code's. One full-quality frame differed by at most 1 brightness level in 255, which is render noise.

## Left out

| Original | Why |
|---|---|
| sobol: sweep runner, campaigns, `Analysis/`, boulders, settled bodies | Runs and analyses simulations; doesn't render |
| sobol: `tui*.py`, `tui_app/`, `job*.py`, `render_backend.py` | Menus and background jobs |
| sobol `render_compare.py` | Stitches finished renders side by side |
| HonoursWin `render_queue.py`, `make_asset_pack.py` | Rendering on a second computer; packaging |
| HonoursWin `DEMGrainsBlenderEarthCam.py` | Makes one Blender object per particle, for about 2,000 at most. `draw_spheres.py` draws the same scene for far more |
| HonoursWin `viz_preprocess_lite.py`, `shape_sampling.py`, `synthetic_flyby_test.py` | Draw stand-in shapes, not dump data |
| HonoursWin `CSVconvert/`, `CSVtoBlender.py`, `OnlyEarth_ApophisTrueSize.py`, `workinglargescaleimport.py` and similar | Older point-mass or manual scripts |

This repository's own git history still holds the full copy of `sobol` it started as. HonoursWin's omitted files are in `~/Code`.
