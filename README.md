# phantom_blender

Turns PHANTOM SPH dumps into Blender images and videos, with extra support for Apophis and its Earth flyby.

## Make a video

# 1. Recommended way to preview the render
python3 render_dumps.py <file_directory> --preview --fov 55

# 2. Standard rendering method 
python3 render_dumps.py ~/runs/2026/12_29_apophis_spin --fov 55 --slowmo 8 --video

Results appear inside the run folder. Your dumps are only read, never changed.

The script works out the dump name, particle count and whether planets are present. If a folder holds several sets of dumps, choose one with `--prefix <file_name_prefix>`

More flags are accessible for changing the settings. The default values for each flag can be found below.

## All options

`python3 render_dumps.py RUN_DIR [options]`. Only `RUN_DIR`, the folder of dumps, is required.

**Input and output**

| Option | Default | What it does |
|---|---|---|
| `--prefix NAME` | found automatically | Which dumps to use, e.g. `spin_run`. Needed only if the folder has several sets |
| `--out FOLDER` | `RUN_DIR/blender_rendering` | Where to save |
| `--preview` | off | Quick test: 2 frames at 960x540 and 32 samples |

**Look**

| Option | Default | What it does |
|---|---|---|
| `--style` | `spheres` | `spheres` draws one per particle; `surface` wraps a mesh around the body. You can list both |
| `--camera` | `auto` | `auto`, `body_only`, `earth_chase` or `earth_fixed`; see "Earth flybys". You can list several |
| `--fov DEGREES` | `70` | Zoom: smaller makes the body bigger |
| `--surface-method` | `sdf` | `surface` style only. `sdf` follows dents; `hull` is a simple outer shell |
| `--no-sun-glare` | glare on | Removes the lens flare. Only matters if the Sun is in the dumps |

**Video and quality**

| Option | Default | What it does |
|---|---|---|
| `--video` | off | Also makes `animation.mp4` |
| `--slowmo N` | `1` | About N frames per dump. `spheres` style only |
| `--fps N` | `24` | Video playback speed |
| `--resolution WxH` | `1920x1080` | Image size |
| `--samples N` | `124` | Higher is cleaner but slower |
| `--max-frames N` | all | Stop after N frames |
| `--resume` | off | Keep finished frames and render only the missing ones. Use the same settings as before |

**Special case**

| Option | Default | What it does |
|---|---|---|
| `--encounter` | none | Only for dumps with exactly one sink: `hyperbola` if it is Earth, `ephemeris` if it is the Sun |

**Overwriting:** the output folder's name includes the style and any changed `--camera`, `--fov`, `--slowmo` or `--preview`, so those renders stay separate. Changing only `--samples`, `--resolution` or `--fps` reuses the same folder and replaces its frames. Use a different `--out` to keep both.

## Change the look

Edit [settings/look.py](settings/look.py): particle size, colours, lights, camera distance and lens flare, each with a short explanation. Then check with `--preview`. Changing it doesn't change the output folder's name, so use a different `--out` to keep an earlier render.

## Earth flybys

Run PHANTOM with these settings, or the flyby can't be rendered properly:

- `apophis_only = F` in the `.setup` file, so Earth is in the dumps.
- **`nfulldump = 1` in the `.in` file.** PHANTOM's default writes mostly "small" dumps, whose rounded-off positions can't resolve Apophis at 1 au. The script skips those and says so.
- An `epoch` and `tmax` that cover the encounter on 13 April 2029. From 10 April, Earth is too far away to see.

| Camera | Shows |
|---|---|
| `--camera auto` | Apophis, looking towards Earth |
| `--camera earth_chase` | From behind Apophis, aimed at Earth. `--fov 25` enlarges Earth |
| `--camera earth_fixed` | Earth held still while Apophis passes; Apophis is tiny |
| `--camera body_only` | Apophis only. `grain_only`, its old name, still works |

- **Not to scale:** Apophis is drawn 250 times too large compared with Earth and its distance, or it would be invisible. Say so if you publish an image.
- **Epoch:** Earth's rotation assumes `epoch = 2029-04-10`. For another epoch, change `DEFAULT_EPOCH_TDB` in `blender/earth_orientation.py`.
- **`phantomflyby` runs** contain Earth as the only extra body. Add `--encounter hyperbola`.

## What each file does

```
render_dumps.py      the command you run; starts the two stages below

settings/            what you might change
    look.py                how renders look: colours, sizes, lights, camera
    setup_paths.py         sets where Blender and Python are, and checks the install
    machine_paths.py         looks those paths up for the other scripts
    local_paths.json         the saved paths (this computer only, not in git)

preprocess/          STAGE 1: dumps -> plain data files (ordinary Python)
    preprocess_dumps.py    entry point
    read_dumps.py          reads dumps; finds particles and planets
    build_spheres.py       data for the spheres style
    smooth_motion.py         smooth paths between dumps, for --slowmo
    build_surface.py       data for the surface style
    fragments.py             separates the main body from loose pieces
    surface_mesh.py          wraps a mesh around particles
    constants.py, path_utils.py

blender/             STAGE 2: data files -> images (Blender's Python)
    render_headless.py     entry point: quality, sky, GPU, video
    draw_spheres.py        spheres style
    geometry_nodes.py        places a sphere on each particle
    draw_surface.py        surface style
    scene_setup.py         camera, lights, Earth, Moon, Sun
    camera_framing.py        Earth camera positions
    earth_orientation.py     which way Earth faces
    sun_geometry.py          where the Sun is
    sun_flare_psf.py         lens flare

assets/              optional textures (see the README there)
docs/SOURCES.md      where each file came from
docs/COMBINING.md    ideas for simplifying further
tests/
```

There are two code folders because there are two Pythons: `sarracen`, which reads the dumps, isn't available inside Blender, and `bpy`, which draws, isn't set up outside it.

## Set up on another computer

1. Install Blender 5.2, then add pandas to its Python:
   `<blender folder>/5.2/python/bin/python3.13 -m pip install pandas`
2. Make a Python environment: `python3 -m venv ~/viz_venv && ~/viz_venv/bin/pip install -r requirements.txt`
3. `python3 settings/setup_paths.py --blender <blender program> --python ~/viz_venv/bin/python --check`

## If something goes wrong

| Message | Meaning |
|---|---|
| `SKIPPED: small dump` | Set `nfulldump = 1` and rerun PHANTOM |
| `exactly one sink` | Add the `--encounter` option it suggests |
| `needs Earth` | An Earth camera was used on a run without Earth |
| `plain look: no rock.blend` | Fine. Optional textures aren't installed |
| `OptiX initialization failed` in `render.log` | Fine. It uses CUDA instead |
| `No GPU found` | `python3 settings/setup_paths.py --device cpu` works, but is slow |

Run the tests with `~/viz_venv/bin/python -m pytest tests`. Add `-m "not blender"` for only the quick ones.
