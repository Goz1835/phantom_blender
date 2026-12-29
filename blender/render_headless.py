"""Stage 2: the script Blender runs. Builds the scene, renders PNGs, encodes the video.

render_dumps.py starts it like this:
    blender --background --python blender/render_headless.py -- \\
        --style spheres|surface --manifest .../manifest.json --output-dir PATH ...

draw_spheres.py or draw_surface.py builds the scene. Then this sets the sky, the quality and
the GPU (the first that works of OPTIX, CUDA, HIP, ONEAPI and METAL) and renders.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

import bpy

# Blender doesn't look for modules next to the script it runs
_BLENDER_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(_BLENDER_DIR), _BLENDER_DIR]
import draw_spheres  # noqa: E402
import draw_surface  # noqa: E402
import look  # noqa: E402
import machine_paths  # noqa: E402
import sun_flare_psf  # noqa: E402

STYLES = ("spheres", "surface")
CAMERAS = ("auto", "body_only", "earth_fixed", "earth_chase")
ASSETS_DIR = Path(machine_paths.host_path(machine_paths.assets_dir()))
WORLD_NAME = "Deep Dark Space with Stars.001"
ROCK_MATERIAL_NAME = draw_spheres.ROCK_MATERIAL_NAME
FLARE_GROUP_NAME = "SunFlare"


# Blender's startup scene (loaded by `blender --background` with no .blend).
# scene_setup.py makes its own camera and lights, so these are never wanted.
_STARTUP_DEFAULTS = (("Cube", "MESH"), ("Camera", "CAMERA"), ("Light", "LIGHT"))


def remove_startup_defaults() -> list:
    """Delete the startup Cube/Camera/Light objects and their now-unused data. Returns names removed."""
    data_for_type = {"MESH": bpy.data.meshes, "CAMERA": bpy.data.cameras, "LIGHT": bpy.data.lights}
    removed = []
    for name, obj_type in _STARTUP_DEFAULTS:
        obj = bpy.data.objects.get(name)
        if obj is None or obj.type != obj_type:
            continue
        data = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if data is not None and data.users == 0:
            data_for_type[obj_type].remove(data)
        removed.append(name)
    return removed


def _set_black_world() -> None:
    """Plain black World -- Blender's default grey one would light the scene like an overcast sky."""
    world = bpy.context.scene.world or bpy.data.worlds.new("World")
    bpy.context.scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)


def setup_sky() -> None:
    """Stars from assets/starfield.exr, or plain black without it."""
    path = ASSETS_DIR / "starfield.exr"
    if not path.is_file():
        print(f"[render] WARNING: {path} not found; black sky instead")
        _set_black_world()
        return

    world = bpy.data.worlds.new(WORLD_NAME)
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()

    output = nt.nodes.new("ShaderNodeOutputWorld")
    background = nt.nodes.new("ShaderNodeBackground")
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    mapping = nt.nodes.new("ShaderNodeMapping")
    texcoord = nt.nodes.new("ShaderNodeTexCoord")

    abs_path = str(path.resolve()).replace("\\", "/")
    env.image = bpy.data.images.load(abs_path, check_existing=True)
    env.projection = "EQUIRECTANGULAR"
    background.inputs["Strength"].default_value = 1.0

    nt.links.new(texcoord.outputs["Generated"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], env.inputs["Vector"])
    nt.links.new(env.outputs["Color"], background.inputs["Color"])
    nt.links.new(background.outputs["Background"], output.inputs["Surface"])

    bpy.context.scene.world = world
    bpy.context.scene.view_settings.view_transform = "AgX"
    print(f"[render] sky from {abs_path}")


def _kernel_image(name, rgb):
    """(h, w, 3) float array as a packed float image (so a saved .blend keeps it; the
    compositor also ignores an unpacked generated image)."""
    import numpy as np
    h, w = rgb.shape[:2]
    img = bpy.data.images.new(name, w, h, float_buffer=True, alpha=True)
    rgba = np.concatenate([rgb[::-1], np.ones((h, w, 1), np.float32)], axis=2)
    img.pixels.foreach_set(rgba.ravel())
    img.pack()
    return img


def _link_kernel(tree, glare, image):
    glare.inputs["Kernel Data Type"].default_value = "Color"
    node = tree.nodes.new("CompositorNodeImage")
    node.image = image
    socket = next(s for s in glare.inputs if s.name == "Kernel" and s.type == "RGBA")
    tree.links.new(node.outputs["Image"], socket)


def _glare_pass(tree, image_socket, glare_type, strength, **inputs):
    glare = tree.nodes.new("CompositorNodeGlare")
    glare.inputs["Type"].default_value = glare_type
    glare.inputs["Threshold"].default_value = look.FLARE_THRESHOLD
    glare.inputs["Strength"].default_value = strength
    for name, value in inputs.items():
        glare.inputs[name].default_value = value
    tree.links.new(image_socket, glare.inputs["Image"])
    return glare


# Blender 5.2 compositor (probed 2026-10-20): a scene has no node_tree; it points
# at a CompositorNodeTree node group via scene.compositing_node_group (None by
# default), and render.use_compositing (default True) applies it. There is no
# Composite node: the group's first Image output socket is the result. The Glare
# node has no glare properties, only input sockets: "Type" (menu: Bloom, Ghosts,
# Streaks, Fog Glow, Simple Star, Sun Beams, Kernel), "Quality" (Low/Medium/High),
# "Threshold" (scene-linear), "Smoothness", "Clamp"/"Maximum", "Strength" (0..1),
# "Size" (0..1, relative to the image), and more per type. Kernel takes an RGBA
# "Kernel" socket with "Kernel Data Type" = "Color". Its "Glare" output is the
# glare alone, so the passes are summed onto the image with Mix (Add) nodes.
def apply_sun_glare(scene) -> None:
    """Add bloom, a starburst and lens ghosts around the Sun, when it is in the scene.

    The starburst and ghosts (sun_flare_psf.py) imitate light passing a 7-bladed iris.
    """
    if bpy.data.objects.get("Sun_Visual") is None:
        return
    tree = bpy.data.node_groups.new(FLARE_GROUP_NAME, "CompositorNodeTree")
    tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    layers = tree.nodes.new("CompositorNodeRLayers")
    layers.scene = scene
    image = layers.outputs["Image"]
    bloom = _glare_pass(tree, image, "Bloom", look.FLARE_BLOOM_STRENGTH, Size=look.FLARE_BLOOM_SIZE)
    starburst = _glare_pass(tree, image, "Kernel", look.FLARE_STARBURST_STRENGTH)
    _link_kernel(tree, starburst, _kernel_image("SunStarburst",
                                                sun_flare_psf.starburst_psf()))
    layers_out = [bloom.outputs["Glare"], starburst.outputs["Glare"]]
    ghosts = sun_flare_psf.ghost_passes() if look.FLARE_GHOSTS else []
    for i, g in enumerate(ghosts):
        glare = _glare_pass(tree, image, "Kernel", g["strength"], Tint=(*g["tint"], 1.0))
        _link_kernel(tree, glare, _kernel_image(f"SunGhost_{i}", g["kernel"]))
        # Scale/rotate about the frame centre: a ghost at k (sun - centre) from the centre.
        place = tree.nodes.new("CompositorNodeTransform")
        place.inputs["Scale"].default_value = g["scale"]
        place.inputs["Angle"].default_value = g["angle"]
        tree.links.new(glare.outputs["Glare"], place.inputs["Image"])
        layers_out.append(place.outputs["Image"])
    total = image
    for layer in layers_out:
        add = tree.nodes.new("ShaderNodeMix")
        add.data_type = "RGBA"
        add.blend_type = "ADD"
        add.inputs["Factor"].default_value = 1.0
        tree.links.new(total, add.inputs[6])
        tree.links.new(layer, add.inputs[7])
        total = add.outputs[2]
    out = tree.nodes.new("NodeGroupOutput")
    tree.links.new(total, out.inputs[0])
    scene.compositing_node_group = tree
    scene.render.use_compositing = True
    print(f"[render] Sun flare: bloom, starburst and {len(ghosts)} ghosts")


# OPTIX and CUDA are NVIDIA; the others are AMD, Intel and Apple.
GPU_BACKENDS = ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL")


def setup_cycles_gpu(scene) -> None:
    """Enable Cycles on the first GPU backend with devices (OPTIX, else CUDA, then
    HIP/ONEAPI/METAL). GPU only — no CPU hybrid. Raises if none."""
    scene.render.engine = "CYCLES"

    cycles_addon = bpy.context.preferences.addons.get("cycles")
    if cycles_addon is None:
        raise RuntimeError("Cycles add-on is not available")
    prefs = cycles_addon.preferences

    backend = None
    for compute in GPU_BACKENDS:
        try:
            prefs.compute_device_type = compute
        except Exception:
            continue
        if hasattr(prefs, "get_devices"):
            try:
                prefs.get_devices()
            except Exception:
                pass
        if hasattr(prefs, "refresh_devices"):
            try:
                prefs.refresh_devices()
            except Exception:
                pass
        gpu_devices = [d for d in prefs.devices if d.type == compute]
        if gpu_devices:
            backend = compute
            break

    if backend is None:
        scene.cycles.device = "CPU"
        raise RuntimeError(
            f"No GPU found for Cycles (tried {'/'.join(GPU_BACKENDS)}); use --device cpu"
        )

    for device in prefs.devices:
        device.use = device.type == backend
    scene.cycles.device = "GPU"
    enabled = [f"{d.name} ({d.type})" for d in prefs.devices if d.use]
    print(
        f"[render] Cycles device=GPU backend={backend} enabled={enabled}"
    )


def setup_cycles_cpu(scene) -> None:
    """Cycles on CPU only -- for machines without a supported GPU (slow; use low --samples)."""
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    print("[render] Cycles device=CPU")


def encode_video(out_dir: Path, n_frames: int, fps: int, video_name: str = "animation.mp4") -> Path:
    """Combine out_dir's frame_*.png sequence into an MP4 via Blender's VSE.

    No separate ffmpeg install needed/expected on this machine -- Blender
    ships its own and writes video directly through the sequencer, the
    no separate step. Raises if the frame count on disk
    doesn't match n_frames -- a silent partial encode would be worse than
    a loud failure here.
    """
    frame_files = sorted(out_dir.glob("frame_*.png"))
    if not frame_files:
        raise RuntimeError(f"no frame_*.png files found in {out_dir} to encode")
    if len(frame_files) != n_frames:
        raise RuntimeError(
            f"expected {n_frames} rendered frame(s) in {out_dir}, found {len(frame_files)}"
        )

    scene = bpy.context.scene
    seq_ed = scene.sequence_editor or scene.sequence_editor_create()
    strip = seq_ed.strips.new_image(
        name="seq", filepath=str(frame_files[0]), channel=1, frame_start=1,
    )
    for f in frame_files[1:]:
        strip.elements.append(f.name)
    strip.frame_final_duration = len(frame_files)

    scene.frame_start, scene.frame_end = 1, len(frame_files)
    scene.render.use_sequencer = True
    # media_type must be set to 'VIDEO' before file_format='FFMPEG' is a
    # valid enum value (Blender 5.2.1: assigning file_format while
    # media_type is still 'IMAGE' raises "enum ... not found").
    scene.render.image_settings.media_type = 'VIDEO'
    scene.render.image_settings.file_format = 'FFMPEG'
    scene.render.ffmpeg.format = 'MPEG4'
    scene.render.ffmpeg.codec = 'H264'
    scene.render.fps = fps

    video_path = out_dir / video_name
    scene.render.filepath = str(video_path)

    print(
        f"[render] Encoding {len(frame_files)} frame(s) to "
        f"{video_path} at {fps} fps"
    )
    bpy.ops.render.render(animation=True)
    print(f"[render] Video written to {video_path}")
    return video_path


def apply_resume(scene, resume) -> None:
    """Skip frames whose PNG is already in the output dir (carry on an interrupted render)."""
    if resume:
        scene.render.use_overwrite = False
        scene.render.use_placeholder = False


# Earth's textures (up to 21600x10800, ~3 GB) plus the volume atmosphere overflow a
# 6 GB laptop GPU; capped at 4K a frame of Mia's 40k flyby went 41 -> 20 s with
# identical pixels (Earth is ~130 px across at 1080p). Persistent data keeps the
# synced scene between frames (-> 16 s, max diff 1/255). Benchmarks 2026-10-13.
# The cap is per image (cap_image_textures) so the 8K clouds stay full size; resampling
# softens city lights/stars slightly vs the old global cap (frame 44 mean 0.72/255).
TEXTURE_MAX_PX = 4096
# Image names kept at full size (case-insensitive substring): the cloud layer, at Max's call.
TEXTURE_CAP_EXEMPT = ("clouds",)
# earth.blend's Surface/Clouds/Atmosphere dice at 1 px per edge (adaptive
# subdivision + true displacement), so triangle count and memory grow with Earth's
# on-screen area: on the 40k flyby approach 10 -> 20 GB and 15 -> 58 s/frame, then
# swapping. At 4 px a frame-44 close-up differs by 0.25/255 mean and memory stays flat.
ADAPTIVE_PIXEL_SIZE_MIN = 4.0


def _has_displacement(obj) -> bool:
    for slot in obj.material_slots:
        tree = getattr(slot.material, "node_tree", None) if slot.material else None
        for node in (tree.nodes if tree else ()):
            if node.type == "OUTPUT_MATERIAL" and any(
                    i.name == "Displacement" and i.is_linked for i in node.inputs):
                return True
    return False


def coarsen_adaptive_subdivision(scene) -> None:
    """Floor adaptive dicing at ADAPTIVE_PIXEL_SIZE_MIN px; off where no material displaces
    (a volume-only atmosphere gains nothing from dicing)."""
    for obj in scene.objects:
        for mod in getattr(obj, "modifiers", ()):
            if mod.type != "SUBSURF" or not getattr(mod, "use_adaptive_subdivision", False):
                continue
            if not _has_displacement(obj):
                mod.use_adaptive_subdivision = False
            elif mod.adaptive_space == "PIXEL" and mod.adaptive_pixel_size < ADAPTIVE_PIXEL_SIZE_MIN:
                mod.adaptive_pixel_size = ADAPTIVE_PIXEL_SIZE_MIN


def apply_gpu_denoise(scene) -> None:
    """Run OIDN on the GPU: on the CPU it was ~7 of 9.5 s per 1080p frame (40k flyby,
    RTX 4050); on the GPU 2.6 s with the same pixels (mean diff 0.01/255, 2026-10-13)."""
    scene.cycles.denoising_use_gpu = True


def cap_image_textures(images) -> None:
    """Shrink file images whose long side exceeds TEXTURE_MAX_PX, keeping aspect, except
    TEXTURE_CAP_EXEMPT. Per image rather than Cycles' global texture_limit_render (which can't
    exempt one), and it frees Blender's own copy too, not just the GPU's."""
    for img in images:
        w, h = img.size
        if img.source != "FILE" or max(w, h) <= TEXTURE_MAX_PX:
            continue
        if any(tag in img.name.lower() for tag in TEXTURE_CAP_EXEMPT):
            continue
        k = TEXTURE_MAX_PX / max(w, h)
        img.scale(max(1, round(w * k)), max(1, round(h * k)))


def apply_render_speedups(scene) -> None:
    """Keep the scene on the GPU between frames, cap image textures at 4K and
    coarsen adaptive subdivision (see the constants above)."""
    scene.render.use_persistent_data = True
    scene.cycles.texture_limit_render = "OFF"  # cap_image_textures() caps per image instead
    coarsen_adaptive_subdivision(scene)


def validate_args(args) -> None:
    """Cross-flag rules argparse can't express. Raises ValueError."""
    if args.slowmo < 1:
        raise ValueError("--slowmo must be >= 1")
    if args.slowmo != 1 and args.style != "spheres":
        raise ValueError("--slowmo needs --style spheres")
    if not 1.0 <= args.fov <= 150.0:
        raise ValueError("--fov must be between 1 and 150 degrees")
    manifest_path = Path(args.manifest)
    if not manifest_path.is_file():
        raise ValueError(f"--manifest not found: {manifest_path}")
    style = json.loads(manifest_path.read_text(encoding="utf-8")).get("style")
    if style != args.style:
        raise ValueError(f"{manifest_path} was made for style {style!r}, not {args.style!r}")


def _parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--style", choices=STYLES, required=True)
    p.add_argument("--manifest", required=True)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--resolution", default="1920x1080")
    p.add_argument("--samples", type=int, default=124)
    p.add_argument("--fps", type=int, default=24)
    p.add_argument("--max-frames", type=int, default=None)
    p.add_argument("--slowmo", type=int, default=1, help="spheres only: frames per dump")
    p.add_argument("--camera", choices=CAMERAS, default="auto")
    p.add_argument("--fov", type=float, default=look.CAMERA_FOV)
    p.add_argument("--device", choices=("gpu", "cpu"), default=machine_paths.cycles_device(),
                   help="Cycles device: gpu (OPTIX/CUDA/HIP/ONEAPI/METAL) or cpu (no GPU); "
                        "default cycles_device from local_paths.json, else gpu")
    p.add_argument("--encode-video", action="store_true", default=False)
    p.add_argument("--resume", action="store_true", default=False,
                   help="keep frame_*.png already in --output-dir and render only the missing ones")
    p.add_argument("--no-sun-glare", dest="sun_glare", action="store_false", default=True,
                   help="skip the Sun bloom, starburst and ghosts (on by default when the scene "
                        "has a Sun_Visual)")
    args = p.parse_args(argv)
    validate_args(args)
    return args


def parse_resolution(text: str):
    m = re.match(r"^(\d+)x(\d+)$", text)
    if not m:
        raise ValueError(f"--resolution must be WxH (got {text!r})")
    return int(m.group(1)), int(m.group(2))


def _make_rock_standin_material():
    mat = bpy.data.materials.new(ROCK_MATERIAL_NAME)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = look.ROCK_COLOUR
    bsdf.inputs["Roughness"].default_value = look.ROCK_ROUGHNESS
    return mat


def load_rock_material() -> None:
    """The rock texture from assets/rock.blend, or a plain colour without it."""
    path = ASSETS_DIR / "rock.blend"
    if not path.is_file():
        print(f"[render] WARNING: {path} not found; plain rock instead")
        _make_rock_standin_material()
        return
    found = False
    with bpy.data.libraries.load(str(path).replace("\\", "/"), link=False) as (data_from, data_to):
        if ROCK_MATERIAL_NAME in data_from.materials:
            data_to.materials = [ROCK_MATERIAL_NAME]
            found = True
    if not found or bpy.data.materials.get(ROCK_MATERIAL_NAME) is None:
        raise RuntimeError(f"material {ROCK_MATERIAL_NAME!r} not found in {path}")


def _line_buffer_std_streams() -> None:
    """Flush print() output per line. Blender's Python block-buffers stdout
    into a pipe (and ignores PYTHONUNBUFFERED), so render.log would otherwise
    stay empty until Blender exits."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(line_buffering=True)


def render_scene(scene, args, out_dir) -> None:
    """Set the quality and render every frame, once the scene is built."""
    if args.slowmo > 1:
        # Frame N*k shows dump k, so frames before N would only repeat the first dump
        scene.frame_start = args.slowmo
    if args.max_frames is not None:
        scene.frame_end = min(scene.frame_end, scene.frame_start + args.max_frames - 1)

    if args.device == "cpu":
        setup_cycles_cpu(scene)
    else:
        setup_cycles_gpu(scene)
        apply_gpu_denoise(scene)
    scene.cycles.samples = args.samples
    apply_render_speedups(scene)
    cap_image_textures(bpy.data.images)
    scene.render.fps = args.fps
    scene.render.use_lock_interface = True  # the draw scripts change meshes during the render

    out_dir.mkdir(parents=True, exist_ok=True)
    scene.render.image_settings.media_type = 'IMAGE'
    scene.render.image_settings.file_format = 'PNG'
    scene.render.filepath = str(out_dir) + "/frame_"
    apply_resume(scene, args.resume)
    if args.sun_glare:
        apply_sun_glare(scene)

    print(f"[render] {args.style}: frames {scene.frame_start}-{scene.frame_end} at {args.resolution}, "
          f"{args.samples} samples, to {out_dir}")
    bpy.ops.render.render(animation=True)
    n_frames = scene.frame_end - scene.frame_start + 1
    print(f"[render] Done — {n_frames} frame(s) written to {out_dir}")

    if args.encode_video:
        encode_video(out_dir, n_frames, args.fps)


def main() -> None:
    _line_buffer_std_streams()
    args = _parse_args()
    # Absolute paths first: loading a .blend file changes Blender's working folder
    out_dir = Path(args.output_dir).resolve()
    manifest = str(Path(args.manifest).resolve())

    remove_startup_defaults()
    scene = bpy.context.scene
    # Before building: the Earth cameras depend on the picture's shape
    scene.render.resolution_x, scene.render.resolution_y = parse_resolution(args.resolution)
    scene.render.resolution_percentage = 100
    if args.style == "spheres":
        load_rock_material()
        draw_spheres.build(manifest, camera=args.camera, fov=args.fov, slowmo=args.slowmo)
    else:
        draw_surface.build(manifest, camera=args.camera, fov=args.fov)
    setup_sky()
    render_scene(scene, args, out_dir)


if __name__ == "__main__":
    main()  # pipeline.py passes --python-exit-code, so an error here counts as a failed render
