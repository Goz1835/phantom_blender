# Ways to simplify further

Items 4 to 6 were done on 29 December 2026. On 30 December, `pipeline.py` was merged into `render_dumps.py`, and the settings files moved into `settings/`. The rest are only ideas. Line counts are approximate. After any change, run the tests and compare a frame with an earlier render.

## Worth doing

| # | Change | Why | Risk |
|---|---|---|---|
| 1 | Put `constants.py` (17 lines) and `path_utils.py` (19) into the files that use them | Too small to earn a file each | Low |
| 2 | Put `geometry_nodes.py` (50) into `draw_spheres.py` | Only used there | Low |
| 3 | Merge `settings/machine_paths.py` and `settings/setup_paths.py` | Same subject. Keep the merged file free of extra packages: Blender imports it | Low |
| 4 | **Done.** Sink-particle DEM support removed, and names like grains, instance and composite changed to particles, spheres and surface | | |
| 5 | **Done.** All look settings are in `settings/look.py` | | |
| 6 | **Done.** `render_headless.py` calls `draw_spheres.build(...)` or `draw_surface.build(...)` instead of editing their text | | |
| 7 | Split `scene_setup.py` into `camera.py` (with `camera_framing.py`) and `solar_system.py` | It does two separate jobs | Medium |

## Only if your needs narrow

| If you never need... | You could remove |
|---|---|
| The surface style | `build_surface.py`, `fragments.py`, `surface_mesh.py`, `draw_surface.py`; also scipy and scikit-image |
| Earth, Moon or Sun | `camera_framing.py`, `earth_orientation.py`, `sun_geometry.py`, `sun_flare_psf.py`, and over half of `scene_setup.py`. **Not advised if you plan to render flybys** |
| Lens flare | `sun_flare_psf.py` |
| Blender for Windows started from WSL | The path conversion in `settings/machine_paths.py` |

## Better kept apart

- **`preprocess/` and `blender/`:** they run in different Pythons, so one script can't do both.
- **`draw_spheres.py` and `draw_surface.py`:** they share little, and each is easier to read alone.
- **`earth_orientation.py` and `sun_geometry.py`:** self-contained astronomy that can be checked without Blender.
- **`read_dumps.py`:** keeping all dump reading in one place means a fix reaches every style.

## Improvements, not simplifications

- A smaller default `PARTICLE_SIZE` in `settings/look.py`. Spheres use the full smoothing length as their radius, so they overlap and slightly enlarge the body.
- Choosing `--fov` automatically from the body's size.
- Reading `epoch` from the `.setup` file, instead of assuming 2029-04-10.
