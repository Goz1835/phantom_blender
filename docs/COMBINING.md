# Ways to simplify further

Nothing here has been done. Line counts are approximate. After any change, run the tests and compare a frame with an earlier render.

## Worth doing

| # | Change | Why | Risk |
|---|---|---|---|
| 1 | Put `constants.py` (11 lines) and `path_utils.py` (19) into the files that use them | Too small to earn a file each | Low |
| 2 | Put `geometry_nodes.py` (50) into `draw_spheres.py` | Only used there | Low |
| 3 | Merge `machine_paths.py` and `setup_paths.py` | Same subject. Keep the merged file free of extra packages: Blender imports it | Low |
| 4 | Remove sink-particle DEM support from `read_dumps.py` | Nothing here can switch it on | Low |
| 5 | Move all look settings into one `look.py` | Colours, lights and camera are spread over three files. **Probably the biggest gain for everyday use** | Medium |
| 6 | Have `render_headless.py` call `draw_spheres.main(settings)` instead of editing its text and running it | The hardest part of the code to follow | Medium |

Suggested order: 1 to 4 together, then 6, then 5, since 6 makes 5 much easier.

## Only if your needs narrow

| If you never need... | You could remove |
|---|---|
| The surface style | `build_surface.py`, `fragments.py`, `surface_mesh.py`, `draw_surface.py`; also scipy and scikit-image |
| Earth, Moon or Sun | `camera_framing.py`, `earth_orientation.py`, `sun_geometry.py`, `sun_flare_psf.py`, and over half of `scene_setup.py`. **Not advised if you plan to render flybys** |
| Lens flare | `sun_flare_psf.py` |
| Blender for Windows started from WSL | The path conversion in `machine_paths.py` |

## Better kept apart

- **`preprocess/` and `blender/`:** they run in different Pythons, so one script can't do both.
- **`draw_spheres.py` and `draw_surface.py`:** they share little, and each is easier to read alone.
- **`earth_orientation.py` and `sun_geometry.py`:** self-contained astronomy that can be checked without Blender.
- **`read_dumps.py`:** keeping all dump reading in one place means a fix reaches every style.

## Improvements, not simplifications

- A `--sphere-size` option. Spheres use the full smoothing length as their radius, so they overlap and slightly enlarge the body.
- Choosing `--fov` automatically from the body's size.
- Reading `epoch` from the `.setup` file, instead of assuming 2029-04-10.
