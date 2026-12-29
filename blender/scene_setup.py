"""Everything in the scene except the asteroid: Earth, Moon, Sun, lights and camera.

Shared by draw_spheres.py and draw_surface.py. Colours, lights and camera settings are in settings/look.py.
Each add_... function assumes a fresh scene, which render_headless.py provides.
"""

import glob
import math
import os

import bpy
import mathutils
import numpy as np
import pandas as pd
from mathutils import Vector

import camera_framing
import earth_orientation
import sun_geometry
from settings import look, machine_paths

EARTH_MODEL_PATH = machine_paths.host_path(machine_paths.assets_dir() + '/earth.blend')
EARTH_PART_NAMES = ['Surface', 'Atmosphere', 'Clouds']
EARTH_SHELL_SCALE = {'Atmosphere': 1.004, 'Clouds': 1.002}
EARTH_RADIUS_KM = 6371.0
MOON_RADIUS_KM = 1737.53
# Blender units per km for Earth, the Moon and distances. Apophis itself uses 50
# (preprocess/constants.py), so it is drawn 250 times too large, or it would be invisible.
SPACE_UNITS_PER_KM = 0.2
# The date at simulation time 0 (the run's .setup `epoch`); see earth_orientation.py.
EARTH_EPOCH_TDB = earth_orientation.DEFAULT_EPOCH_TDB
CAM_CLIP_START = 0.01
CAM_CLIP_END = 20_000_000.0
EARTH_FIXED_SUBSAMPLES = 8  # Earth positions sampled between dumps when framing the path


def has_planets(bodies_dir):
    """True when the dumps hold Earth or the Sun."""
    return bool({'Earth', 'Sun'} & body_names(bodies_dir))


def body_names(bodies_dir):
    """Names in the first bodies CSV ('Earth', 'Moon', ..., 'Apophis')."""
    first = min(glob.glob(os.path.join(bodies_dir, '*.csv')))
    return set(pd.read_csv(first, usecols=['name'])['name'].astype(str))


def body_centre(points):
    """Where the camera aims: the middle of the innermost 80% of particles, so debris doesn't pull it away."""
    n = max(1, int(len(points) * 0.8))
    d2 = (points * points).sum(axis=1)
    return Vector(points[np.argpartition(d2, n - 1)[:n]].mean(axis=0))


def _object_base_name(name):
    if '.' in name:
        head, tail = name.rsplit('.', 1)
        if tail.isdigit():
            return head
    return name


def _parent_part_to_empty(obj, empty_obj):
    mw = obj.matrix_world.copy()
    obj.parent = empty_obj
    obj.matrix_parent_inverse = empty_obj.matrix_world.inverted()
    obj.matrix_world = mw


def _world_aabb(obj, evaluated):
    """World-space bounding box (min, max), optionally with modifiers applied."""
    ev = obj
    if evaluated:
        try:
            ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        except RuntimeError:
            pass
    m = ev.matrix_world
    min_co = Vector((1e30, 1e30, 1e30))
    max_co = Vector((-1e30, -1e30, -1e30))
    for corner in ev.bound_box:
        w = m @ Vector(corner)
        min_co.x, min_co.y, min_co.z = (min(min_co[i], w[i]) for i in range(3))
        max_co.x, max_co.y, max_co.z = (max(max_co[i], w[i]) for i in range(3))
    return min_co, max_co


def _world_aabb_center(obj):
    min_co, max_co = _world_aabb(obj, evaluated=False)
    return (min_co + max_co) * 0.5


def _mesh_world_aabb_half_max_extent(obj):
    min_co, max_co = _world_aabb(obj, evaluated=True)
    extent = max_co - min_co
    return max(extent.x, extent.y, extent.z) * 0.5


def _soften_ocean_glint(surf):
    """Set settings/look.py's ocean roughness and specular on Earth's surface.

    earth.blend's own ocean is so shiny that it mirrors the Sun as one sharp spot."""
    for slot in surf.material_slots:
        mat = slot.material
        if mat is None or mat.node_tree is None:
            continue
        for bsdf in (n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'):
            if look.EARTH_SPECULAR is not None:
                bsdf.inputs['Specular IOR Level'].default_value = look.EARTH_SPECULAR
            rough = bsdf.inputs['Roughness']
            if look.EARTH_OCEAN_ROUGHNESS is None:
                continue
            if not rough.is_linked:
                rough.default_value = look.EARTH_OCEAN_ROUGHNESS
                continue
            src = rough.links[0].from_node
            if src.type == 'MAP_RANGE':
                # Mask 1 = ocean -> 'To Max' (float socket; the vector twin shares the name).
                to_max = next(s for s in src.inputs if s.name == 'To Max' and s.type == 'VALUE')
                to_max.default_value = look.EARTH_OCEAN_ROUGHNESS
            else:
                print(f'WARNING: Earth roughness fed by {src.type}; ocean glint left as is.')


def _append_earth_model(earth_empty, target_radius_bu):
    """Load Earth's surface, atmosphere and clouds from assets/earth.blend, scaled to size."""
    blend_path = os.path.abspath(os.path.normpath(EARTH_MODEL_PATH))
    if not os.path.isfile(blend_path):
        print(f'WARNING: {blend_path} not found; Earth is a plain sphere.')
        return False

    part_set = set(EARTH_PART_NAMES)
    with bpy.data.libraries.load(blend_path, link=False) as (data_from, data_to):
        names = list(data_from.objects)
        chosen = [n for n in names if n in part_set]
        if not chosen:
            base_parts = {_object_base_name(p) for p in EARTH_PART_NAMES}
            chosen = [n for n in names if _object_base_name(n) in base_parts]
        if not chosen:
            print(f'WARNING: no objects in {blend_path} matched {EARTH_PART_NAMES!r} '
                  f'(available: {sorted(names)}) — falling back to bare sphere.')
            data_to.objects = []
            return False
        data_to.objects = chosen

    coll = bpy.context.scene.collection
    appended = [obj for obj in data_to.objects if obj is not None]
    for obj in appended:
        try:
            coll.objects.link(obj)
        except RuntimeError:
            pass
    mesh_objs = [o for o in appended if o.type == 'MESH']
    if not mesh_objs:
        print(f'WARNING: {blend_path} appended no mesh objects — falling back to bare sphere.')
        return False

    surf = next((o for o in mesh_objs if _object_base_name(o.name) == 'Surface'), mesh_objs[0])
    _soften_ocean_glint(surf)
    E = earth_empty.matrix_world.translation.copy()
    # Centre the model on the Empty via Surface's bbox centre so the Earth sits exactly where its
    # keyframes put it even if the source .blend has it off-origin.
    delta = E - _world_aabb_center(surf)
    for obj in mesh_objs:
        obj.matrix_world = mathutils.Matrix.Translation(delta) @ obj.matrix_world

    reference_radius = _mesh_world_aabb_half_max_extent(surf)
    if reference_radius <= 0:
        print('WARNING: measured Earth reference radius <= 0 — falling back to bare sphere.')
        return False

    scale_factor = target_radius_bu / reference_radius
    S = (
        mathutils.Matrix.Translation(E)
        @ mathutils.Matrix.Diagonal((scale_factor, scale_factor, scale_factor, 1.0))
        @ mathutils.Matrix.Translation(-E)
    )
    for obj in mesh_objs:
        obj.matrix_world = S @ obj.matrix_world

    for obj in mesh_objs:
        extra = EARTH_SHELL_SCALE.get(_object_base_name(obj.name))
        if extra and extra != 1.0:
            Sx = (
                mathutils.Matrix.Translation(E)
                @ mathutils.Matrix.Diagonal((extra, extra, extra, 1.0))
                @ mathutils.Matrix.Translation(-E)
            )
            obj.matrix_world = Sx @ obj.matrix_world

    for obj in mesh_objs:
        _parent_part_to_empty(obj, earth_empty)
        base = _object_base_name(obj.name)
        if base in ('Surface', 'Clouds'):
            obj.rotation_mode = 'QUATERNION'

    print(f'Earth imported from {os.path.basename(blend_path)}: '
          f'{sorted(_object_base_name(o.name) for o in mesh_objs)}, '
          f'scale_factor={scale_factor:.6g}.')
    return True


def add_earth(has_planets, bodies_dir):
    """Earth under an Empty called 'Earth': the model from assets/earth.blend, or a plain sphere."""
    if not has_planets or 'Earth' not in body_names(bodies_dir):
        return None
    earth_empty = bpy.data.objects.new('Earth', None)
    bpy.context.scene.collection.objects.link(earth_empty)
    radius_bu = EARTH_RADIUS_KM * SPACE_UNITS_PER_KM

    if _append_earth_model(earth_empty, radius_bu):
        return earth_empty

    bpy.ops.mesh.primitive_uv_sphere_add(
        radius=radius_bu, segments=32, ring_count=16, location=(0.0, 0.0, 0.0)
    )
    surf = bpy.context.object
    surf.name = 'Surface'
    surf.rotation_mode = 'QUATERNION'
    _parent_part_to_empty(surf, earth_empty)
    print(f'Earth: plain sphere (radius {radius_bu:.1f} BU).')
    return earth_empty


def keyframe_bodies(bodies_dir, frame_count, has_planets, earth_empty):
    """Keyframe Earth, the Moon and the Sun, one timeline frame per dump.

    With a Sun in the dumps, the lamp points from it. In a flyby with only Earth
    (--encounter hyperbola), sun_geometry.py works out the real 2029 Sun direction from
    the shape of the orbit. If it can't, the lamp keeps look.SUN_DIRECTION.
    """
    if not has_planets:
        return
    sun_lamp = bpy.data.objects.get('SunLight')
    moon_empty = bpy.data.objects.get('Moon')
    sun_body = bpy.data.objects.get('Sun_Visual')

    bodies_csvs = sorted(glob.glob(os.path.join(bodies_dir, '*.csv')))
    n = min(frame_count, len(bodies_csvs))

    names = body_names(bodies_dir)
    hyperbola = 'Sun' not in names and 'Earth' in names
    sun_frame = sun_geometry.hyperbola_frame_from_bodies_dir(bodies_dir) if hyperbola else None
    if hyperbola and sun_frame is None:
        print('WARNING: hyperbola Sun fit unavailable (fewer than 3 frames or degenerate orbit); '
              'using fixed lamp direction, no Sun visual')

    spin_check = earth_orientation.SpinStepCheck()
    spin_logged = False
    max_earth_bu = 0.0

    for i in range(n):
        frame = bpy.context.scene.frame_start + i
        bpy.context.scene.frame_set(frame)
        df = pd.read_csv(bodies_csvs[i])
        apo = df[df['name'] == 'Apophis']
        if apo.empty:
            continue
        apo = apo.iloc[0]

        if earth_empty is not None and 'Earth' in df['name'].values:
            earth = df[df['name'] == 'Earth'].iloc[0]
            ex = (float(earth['x_km']) - float(apo['x_km'])) * SPACE_UNITS_PER_KM
            ey = (float(earth['y_km']) - float(apo['y_km'])) * SPACE_UNITS_PER_KM
            ez = (float(earth['z_km']) - float(apo['z_km'])) * SPACE_UNITS_PER_KM
            earth_empty.location = (ex, ey, ez)
            earth_empty.keyframe_insert(data_path='location', frame=frame)
            max_earth_bu = max(max_earth_bu, math.sqrt(ex * ex + ey * ey + ez * ez))
            if 'time_s' in earth.index and pd.notna(earth['time_s']):
                t_s = float(earth['time_s'])
                if not spin_logged:
                    spin_logged = True
                    if 'Sun' in df['name'].values:
                        print(f'Earth time-of-day: epoch {EARTH_EPOCH_TDB} TDB + time_s.')
                    elif sun_frame is not None:
                        print('Earth time-of-day: real 2029 (hyperbola mapped to closest approach)')
                    else:
                        print('Earth time-of-day: arbitrary (no Sun row, e.g. hyperbola); '
                              'spin rate still sidereal.')
                warning = spin_check.warning(t_s, frame)
                if warning:
                    print(warning)
                if sun_frame is not None:
                    q = mathutils.Quaternion(sun_geometry.earth_quaternion_scene(sun_frame, t_s))
                else:
                    q = mathutils.Quaternion(earth_orientation.earth_quaternion(t_s, EARTH_EPOCH_TDB))
                for child in earth_empty.children_recursive:
                    if child.name.startswith('Surface') or child.name.startswith('Clouds'):
                        child.rotation_quaternion = q
                        child.keyframe_insert(data_path='rotation_quaternion', frame=frame)

        if 'Sun' in df['name'].values:
            sun = df[df['name'] == 'Sun'].iloc[0]
            sx = float(sun['x_km']) - float(apo['x_km'])
            sy = float(sun['y_km']) - float(apo['y_km'])
            sz = float(sun['z_km']) - float(apo['z_km'])
            direction = Vector((sx, sy, sz))
            if direction.length > 1e-6:
                direction.normalize()
                sun_lamp.rotation_euler = (-direction).to_track_quat('-Z', 'Y').to_euler()
                sun_lamp.keyframe_insert(data_path='rotation_euler', frame=frame)
        elif sun_frame is not None:
            direction = Vector(sun_geometry.sun_direction_scene(sun_frame, float(apo['time_s'])))
            if sun_lamp is not None:
                sun_lamp.rotation_euler = (-direction).to_track_quat('-Z', 'Y').to_euler()
                sun_lamp.keyframe_insert(data_path='rotation_euler', frame=frame)
            if sun_body is not None:
                try:
                    sun_body.location = sun_geometry.sun_visual_location(direction)
                    sun_body.keyframe_insert(data_path='location', frame=frame)
                except ValueError:
                    pass

        if moon_empty is not None and 'Moon' in df['name'].values:
            moon = df[df['name'] == 'Moon'].iloc[0]
            mx = (float(moon['x_km']) - float(apo['x_km'])) * SPACE_UNITS_PER_KM
            my = (float(moon['y_km']) - float(apo['y_km'])) * SPACE_UNITS_PER_KM
            mz = (float(moon['z_km']) - float(apo['z_km'])) * SPACE_UNITS_PER_KM
            moon_empty.location = (mx, my, mz)
            moon_empty.keyframe_insert(data_path='location', frame=frame)

        if sun_body is not None and 'Sun' in df['name'].values:
            sun = df[df['name'] == 'Sun'].iloc[0]
            try:
                sun_body.location = sun_geometry.sun_visual_location((
                    float(sun['x_km']) - float(apo['x_km']),
                    float(sun['y_km']) - float(apo['y_km']),
                    float(sun['z_km']) - float(apo['z_km']),
                ))
                sun_body.keyframe_insert(data_path='location', frame=frame)
            except ValueError:
                pass  # zero-length direction: keep the previous key

    # The Sun visual sits SUN_VISUAL_DISTANCE_BU from Apophis; Earth must stay well
    # inside that (a tenth) so the sphere sits beyond Earth on every frame.
    occlude_bu = sun_geometry.SUN_VISUAL_DISTANCE_BU / 10.0
    if max_earth_bu > occlude_bu:
        print(f'WARNING: Earth keyed {max_earth_bu:.4g} BU from Apophis, beyond '
              f'SUN_VISUAL_DISTANCE_BU / 10 = {occlude_bu:.4g} BU; it may occlude the Sun visual.')


def add_camera(frame_count, core_fn, earth_empty, has_planets, camera='auto', fov=look.CAMERA_FOV,
               rotation_interp=None):
    """Add the camera and keyframe it, one timeline frame per dump.

    ``core_fn(i)`` returns the middle of the body in dump ``i``. ``fov`` is the field of view
    in degrees across the picture's long side. ``rotation_interp`` sets how the rotation moves
    between dumps (None = Blender's default).

    Between dumps the keyframed rotation alone would drift off the body by a few degrees, so
    a Track To constraint keeps the camera aimed at an Empty that follows the body.
    """
    scene = bpy.context.scene
    cam_data = bpy.data.cameras.new('Camera')
    cam_data.lens_unit = 'FOV'
    cam_data.angle = math.radians(fov)
    cam_data.clip_start = CAM_CLIP_START
    cam_data.clip_end = CAM_CLIP_END
    cam_obj = bpy.data.objects.new('Camera', cam_data)
    scene.collection.objects.link(cam_obj)
    cam_obj.rotation_mode = 'QUATERNION'
    scene.camera = cam_obj

    if camera == 'earth_fixed':
        return _setup_earth_fixed_camera(cam_obj, frame_count, earth_empty)
    if camera == 'earth_chase':
        return _setup_earth_chase_camera(cam_obj, frame_count, core_fn, earth_empty)

    use_earth = camera == 'auto' and earth_empty is not None
    n = min(scene.frame_end - scene.frame_start + 1, frame_count)
    _Z = Vector((0.0, 0.0, 1.0))
    _X = Vector((1.0, 0.0, 0.0))
    angle_rad = math.radians(look.EARTH_CAMERA_ANGLE)
    cos_a, sin_a = math.cos(angle_rad), math.sin(angle_rad)
    if not use_earth:
        az = math.radians(look.BODY_CAMERA_AZIMUTH)
        el = math.radians(look.BODY_CAMERA_ELEVATION)
        body_offset = Vector((
            math.cos(el) * math.cos(az),
            math.cos(el) * math.sin(az),
            math.sin(el),
        )).normalized()

    aim = bpy.data.objects.new('CameraAim', None)
    scene.collection.objects.link(aim)

    prev_q = None
    for i in range(n):
        frame = scene.frame_start + i
        scene.frame_set(frame)
        core = core_fn(i)
        if use_earth:
            earth_pos = earth_empty.matrix_world.translation.copy()
            earth_vec = earth_pos - core
            dist = earth_vec.length
            earth_from_core = earth_vec / dist if dist > 1e-6 else _X.copy()
            offset_dir = earth_from_core.cross(_Z)
            if offset_dir.length < 1e-4:
                offset_dir = earth_from_core.cross(_X)
            if offset_dir.length < 1e-4:
                offset_dir = Vector((0.0, 1.0, 0.0))
            offset_dir.normalize()
            # Pull back away from Earth (-earth_from_core) and tilt sideways
            # (offset_dir) so Earth stays in frame beyond the tracked core.
            cam_pos = core + (-earth_from_core * cos_a + offset_dir * sin_a) * look.CAMERA_DISTANCE
        else:
            cam_pos = core + body_offset * look.CAMERA_DISTANCE
        q = (core - cam_pos).normalized().to_track_quat('-Z', 'Y')
        if prev_q is not None and q.dot(prev_q) < 0.0:
            q.negate()
        prev_q = q.copy()
        cam_obj.location = cam_pos
        cam_obj.rotation_quaternion = q
        cam_obj.keyframe_insert(data_path='location', frame=frame)
        cam_obj.keyframe_insert(data_path='rotation_quaternion', frame=frame)
        aim.location = core
        aim.keyframe_insert(data_path='location', frame=frame)
    if rotation_interp:
        for fc in _fcurves(cam_obj, 'rotation_quaternion'):
            for kp in fc.keyframe_points:
                kp.interpolation = rotation_interp
    track = cam_obj.constraints.new('TRACK_TO')
    track.target = aim
    track.track_axis = 'TRACK_NEGATIVE_Z'
    track.up_axis = 'UP_Y'
    return cam_obj


def _need_earth(earth_empty, camera):
    if earth_empty is None:
        raise ValueError(f"camera {camera!r} needs Earth, but it isn't in the dumps (apophis_only = T?)")


def _setup_earth_chase_camera(cam_obj, frame_count, core_fn, earth_empty):
    """Over-the-shoulder chase: keyed behind the core on the Earth line, Track To on Earth.

    The Track To targets an Empty parented to Earth with use_target_z,
    whose Z is the orbit normal, so Earth is centred on every frame (also between keys
    under --slowmo) and screen-up stays the orbit normal, which the Earth line never
    crosses.
    """
    _need_earth(earth_empty, 'earth_chase')
    scene = bpy.context.scene
    n = min(scene.frame_end - scene.frame_start + 1, frame_count)
    cores, earths = [], []
    for i in range(n):
        scene.frame_set(scene.frame_start + i)
        cores.append(tuple(core_fn(i)))
        earths.append(tuple(earth_empty.matrix_world.translation))
    aspect = scene.render.resolution_x / max(1, scene.render.resolution_y)
    offsets, up = camera_framing.earth_chase_offsets(
        cores, earths, cam_obj.data.angle, aspect, ref_fov_rad=math.radians(look.CAMERA_FOV),
        ref_dist_bu=look.CAMERA_DISTANCE, drop=look.CHASE_CAMERA_DROP,
    )
    for i in range(n):
        cam_obj.location = Vector(cores[i]) + Vector(offsets[i])
        cam_obj.keyframe_insert(data_path='location', frame=scene.frame_start + i)

    aim = bpy.data.objects.new('EarthAim', None)
    scene.collection.objects.link(aim)
    aim.parent = earth_empty
    aim.matrix_parent_inverse = mathutils.Matrix.Identity(4)
    aim.location = (0.0, 0.0, 0.0)
    aim.rotation_mode = 'QUATERNION'
    aim.rotation_quaternion = Vector(up).to_track_quat('Z', 'Y')
    track = cam_obj.constraints.new('TRACK_TO')
    track.target = aim
    track.track_axis = 'TRACK_NEGATIVE_Z'
    track.up_axis = 'UP_Y'
    track.use_target_z = True
    scene.frame_set(scene.frame_start)
    print(f'Camera mode: Earth chase ({n} frames, {Vector(offsets[0]).length:.0f} BU behind the core, '
          f'fov {math.degrees(cam_obj.data.angle):.0f} deg).')
    return cam_obj


def _setup_earth_fixed_camera(cam_obj, frame_count, earth_empty):
    """Parent the camera to the Earth empty at one pose that frames Earth + Apophis's path.

    The Earth empty only translates (its Surface/Clouds children carry the spin), so
    Earth stays still on screen and Apophis (at the scene origin) crosses the frame.
    """
    _need_earth(earth_empty, 'earth_fixed')
    scene = bpy.context.scene
    n = min(scene.frame_end - scene.frame_start + 1, frame_count)
    # Sample between keys too: Earth's Bezier location curve bulges past the keyed
    # points, and a --slowmo or motion-blur frame shows those in-betweens.
    earth_pos = []
    for i in range(n):
        for k in range(EARTH_FIXED_SUBSAMPLES if i < n - 1 else 1):
            scene.frame_set(scene.frame_start + i, subframe=k / EARTH_FIXED_SUBSAMPLES)
            earth_pos.append(tuple(earth_empty.matrix_world.translation))
    aspect = scene.render.resolution_x / max(1, scene.render.resolution_y)
    offset, right, up = camera_framing.earth_fixed_pose(
        earth_pos, EARTH_RADIUS_KM * SPACE_UNITS_PER_KM, cam_obj.data.angle, aspect,
        tilt_deg=look.FIXED_CAMERA_TILT, margin=look.FIXED_CAMERA_MARGIN,
        window_ca_factor=look.FIXED_CAMERA_WINDOW,
    )
    right, up = Vector(right), Vector(up)
    rot = mathutils.Matrix((right, up, right.cross(up))).transposed()  # columns = local X, Y, Z
    cam_obj.parent = earth_empty
    cam_obj.matrix_parent_inverse = mathutils.Matrix.Identity(4)
    cam_obj.location = Vector(offset)
    cam_obj.rotation_quaternion = rot.to_quaternion()
    scene.frame_set(scene.frame_start)
    print(f'Camera mode: Earth-fixed ({n} frames framed, {Vector(offset).length:.0f} BU from Earth).')
    return cam_obj


def _fcurves(obj, data_path):
    """F-curves of ``obj`` for ``data_path`` (legacy action.fcurves or 4.4+ layered actions)."""
    ad = obj.animation_data
    action = ad.action if ad else None
    if action is None:
        return []
    fcurves = list(getattr(action, 'fcurves', None) or [])
    if not fcurves:
        for layer in getattr(action, 'layers', []):
            for strip in getattr(layer, 'strips', []):
                for bag in getattr(strip, 'channelbags', []):
                    fcurves.extend(bag.fcurves)
    return [fc for fc in fcurves if fc.data_path == data_path]


def add_sun_lamp(has_planets, bodies_dir):
    """The light from the Sun. keyframe_bodies() turns it when the Sun's direction is known."""
    lamp_data = bpy.data.lights.new('SunLight', 'SUN')
    lamp_data.energy = look.SUN_BRIGHTNESS
    lamp_data.angle = look.SUN_SOFTNESS
    lamp = bpy.data.objects.new('SunLight', lamp_data)
    bpy.context.scene.collection.objects.link(lamp)
    if not has_planets or 'Sun' not in body_names(bodies_dir):
        sun_dir = Vector(look.SUN_DIRECTION).normalized()
        lamp.rotation_euler = (-sun_dir).to_track_quat('-Z', 'Y').to_euler()


def _body_sphere(empty_name, body_name, radius_bu, material):
    bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0.0, 0.0, 0.0))
    empty = bpy.context.object
    empty.name = empty_name
    bpy.ops.mesh.primitive_uv_sphere_add(
        radius=radius_bu, segments=32, ring_count=16, location=(0.0, 0.0, 0.0)
    )
    sphere = bpy.context.object
    sphere.name = body_name
    if sphere.data.materials:
        sphere.data.materials[0] = material
    else:
        sphere.data.materials.append(material)
    _parent_part_to_empty(sphere, empty)
    return empty


def add_moon(has_planets, bodies_dir):
    """A grey sphere, when the dumps hold the Moon."""
    if not has_planets or 'Moon' not in body_names(bodies_dir):
        return
    mat = bpy.data.materials.new('Moon_Surface')
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes['Principled BSDF']
    bsdf.inputs['Base Color'].default_value = look.MOON_COLOUR
    bsdf.inputs['Roughness'].default_value = 0.95
    _body_sphere('Moon', 'Moon_Body', MOON_RADIUS_KM * SPACE_UNITS_PER_KM, mat)


def add_sun_disk(has_planets, bodies_dir):
    """The Sun you can see: a glowing sphere at its real 2029 apparent size.

    Made when the dumps hold the Sun, or its direction can be worked out from a flyby orbit.
    Only the camera sees it. The light itself comes from add_sun_lamp().
    """
    if not has_planets or ('Sun' not in body_names(bodies_dir)
                           and sun_geometry.hyperbola_frame_from_bodies_dir(bodies_dir) is None):
        return
    mat = bpy.data.materials.new('Sun_Surface')
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes['Principled BSDF']
    bsdf.inputs['Base Color'].default_value = look.SUN_COLOUR
    bsdf.inputs['Emission Color'].default_value = look.SUN_COLOUR
    bsdf.inputs['Emission Strength'].default_value = sun_geometry.sun_disk_emission_strength(look.SUN_BRIGHTNESS)
    empty = _body_sphere('Sun_Visual', 'Sun_Body', sun_geometry.sun_visual_radius_bu(), mat)
    sphere = empty.children[0]
    sphere.visible_camera = True
    sphere.visible_diffuse = False
    sphere.visible_glossy = False
    sphere.visible_transmission = False
    sphere.visible_volume_scatter = False
    sphere.visible_shadow = False


def add_camera_light(cam_obj):
    """A lamp at the camera, so the side of Apophis facing it isn't black."""
    data = bpy.data.lights.new('CameraLight', 'POINT')
    data.energy = look.CAMERA_LIGHT_BRIGHTNESS
    light = bpy.data.objects.new('CameraLight', data)
    bpy.context.scene.collection.objects.link(light)
    light.parent = cam_obj
