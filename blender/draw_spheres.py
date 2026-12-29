"""Sphere style: draw one sphere per particle.

render_headless.py calls build(). Colours and sizes are in settings/look.py.
"""
import json
import os
from collections import OrderedDict

import bmesh
import bpy
import numpy as np

import geometry_nodes
import scene_setup
from preprocess.smooth_motion import evaluate as bezier_evaluate
from settings import look

ROCK_MATERIAL_NAME = 'Procedural rock'
ROT_ATTR = 'rot'
PRESENT_ATTR = 'present'
# Blender picks each particle's random shade from these two names, so renaming either one
# reshuffles the colours.
POINTS_OBJECT = 'DEM_InstancePoints'
SPHERE_OBJECT = 'DEM_InstanceMesh'

# What the frame handler needs while Blender renders. Set by build().
_state = {}


def build(manifest_path, *, camera='auto', fov=look.CAMERA_FOV, slowmo=1):
    """Build the whole scene from stage 1's manifest.json."""
    with open(manifest_path, encoding='utf-8') as fh:
        manifest = json.load(fh)
    data_dir = os.path.dirname(os.path.abspath(manifest_path))
    points_dir = os.path.join(data_dir, manifest['points_dir'])
    bodies_dir = os.path.normpath(os.path.join(data_dir, manifest['bodies_dir']))
    points_files = [os.path.join(points_dir, f'{fid}.npz') for fid in manifest['frame_ids']]
    n_frames = len(points_files)

    # Everything is keyframed with one timeline frame per dump. The slow motion stretch
    # comes last: with it on, the setup below would sample positions at the wrong times.
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.frame_start = 1
    scene.frame_end = n_frames

    _state.update(files=points_files, loaded=OrderedDict(), shown=0)
    points = _make_particles(points_files[0])
    print(f'spheres: {len(points.data.vertices):,} particles, {n_frames} dump(s)')

    has_planets = scene_setup.has_planets(bodies_dir)
    scene_setup.add_sun_lamp(has_planets, bodies_dir)
    earth = scene_setup.add_earth(has_planets, bodies_dir)
    scene_setup.add_moon(has_planets, bodies_dir)
    scene_setup.add_sun_disk(has_planets, bodies_dir)
    scene_setup.keyframe_bodies(bodies_dir, n_frames, has_planets, earth)

    def centre(i):
        # Particles that aren't in this dump hold an old position, so leave them out
        d = np.load(points_files[i])
        return scene_setup.body_centre(d['pos'][d['present']].astype(np.float64))

    cam = scene_setup.add_camera(n_frames, centre, earth, has_planets, camera=camera, fov=fov,
                                 rotation_interp='LINEAR')
    scene_setup.add_camera_light(cam)

    if slowmo != 1:
        scene.frame_end = n_frames * slowmo
        scene.render.frame_map_old = 100
        scene.render.frame_map_new = 100 * slowmo
    bpy.app.handlers.frame_change_pre.append(_show_frame)
    scene.frame_set(scene.frame_start)


# ---- particles

def _make_particles(points_file):
    """A point per particle, with a sphere placed on each by geometry_nodes.py."""
    d = np.load(points_file)
    n = len(d['pos'])
    mesh = bpy.data.meshes.new('Particles')
    mesh.vertices.add(n)
    mesh.vertices.foreach_set('co', d['pos'].astype(np.float32).ravel())
    mesh.update()

    radius = d['radius'].astype(np.float32) * np.float32(look.PARTICLE_SIZE)
    mesh.attributes.new(geometry_nodes.RADIUS_ATTR, 'FLOAT', 'POINT').data.foreach_set('value', radius)
    mesh.attributes.new(ROT_ATTR, 'FLOAT_VECTOR', 'POINT').data.foreach_set(
        'vector', d['rot'].astype(np.float32).ravel())
    mesh.attributes.new(PRESENT_ATTR, 'BOOLEAN', 'POINT').data.foreach_set('value', d['present'])

    points = bpy.data.objects.new(POINTS_OBJECT, mesh)
    bpy.context.scene.collection.objects.link(points)
    sphere = bpy.data.objects.new(SPHERE_OBJECT, _make_sphere())
    bpy.context.scene.collection.objects.link(sphere)
    sphere.hide_render = True  # only its copies are drawn
    sphere.hide_viewport = True

    group, _modifier = geometry_nodes.build_geometry_nodes(points, sphere)
    _drive_from_attribute(group, 'Rotation', ROT_ATTR, 'FLOAT_VECTOR')
    _drive_from_attribute(group, 'Selection', PRESENT_ATTR, 'BOOLEAN')  # draws only particles in this dump
    return points


def _make_sphere():
    mesh = bpy.data.meshes.new('ParticleSphere')
    bm = bmesh.new()
    try:
        bmesh.ops.create_uvsphere(bm, u_segments=look.SPHERE_SEGMENTS, v_segments=look.SPHERE_RINGS, radius=1.0)
        bm.to_mesh(mesh)
    finally:
        bm.free()
    mesh.materials.append(_particle_material())
    return mesh


def _drive_from_attribute(group, input_name, attribute, data_type):
    """Feed a per-particle attribute into the node that places the spheres."""
    place = next(n for n in group.nodes if n.bl_idname == 'GeometryNodeInstanceOnPoints')
    attr = group.nodes.new('GeometryNodeInputNamedAttribute')
    attr.data_type = data_type
    attr.inputs['Name'].default_value = attribute
    group.links.new(attr.outputs['Attribute'], place.inputs[input_name])


# ---- colours

def _particle_material():
    """The rock material (loaded by render_headless.py), adjusted for many small spheres.

    The rock texture is laid out in object coordinates. Every sphere is one unit mesh scaled
    to size, so without multiplying by the radius the texture would be stretched on it.
    """
    mat = bpy.data.materials[ROCK_MATERIAL_NAME].copy()
    mat.name = 'ParticleRock'
    nt = mat.node_tree
    for tc in [n for n in nt.nodes if n.bl_idname == 'ShaderNodeTexCoord']:
        out = tc.outputs['Object']
        targets = [link.to_socket for link in out.links]
        if not targets:
            continue
        attr = nt.nodes.new('ShaderNodeAttribute')
        attr.attribute_type = 'INSTANCER'
        attr.attribute_name = geometry_nodes.RADIUS_ATTR
        scale = nt.nodes.new('ShaderNodeVectorMath')
        scale.operation = 'SCALE'
        nt.links.new(out, scale.inputs[0])
        nt.links.new(attr.outputs['Fac'], scale.inputs['Scale'])
        for sock in targets:
            nt.links.new(scale.outputs['Vector'], sock)
    if look.COLOUR_VARIATION:
        _add_colour_variation(nt)
    return mat


def _add_colour_variation(nt):
    """Give each particle a random brightness, hue, saturation and tint (ranges in settings/look.py)."""
    bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is None:
        return
    base = bsdf.inputs['Base Color']
    info = nt.nodes.new('ShaderNodeObjectInfo')  # its Random output is one number per particle
    hsv = nt.nodes.new('ShaderNodeHueSaturation')
    if base.links:
        src = base.links[0].from_socket
        nt.links.remove(base.links[0])
        nt.links.new(src, hsv.inputs['Color'])
    else:
        hsv.inputs['Color'].default_value = base.default_value
    for (low, high), sock in ((look.BRIGHTNESS_RANGE, 'Value'), (look.HUE_RANGE, 'Hue'),
                              (look.SATURATION_RANGE, 'Saturation')):
        mr = nt.nodes.new('ShaderNodeMapRange')
        mr.inputs['To Min'].default_value = low
        mr.inputs['To Max'].default_value = high
        nt.links.new(info.outputs['Random'], mr.inputs['Value'])
        nt.links.new(mr.outputs['Result'], hsv.inputs[sock])
    tint = nt.nodes.new('ShaderNodeValToRGB')
    tint.color_ramp.elements[0].color = look.TINT_FROM
    tint.color_ramp.elements[1].color = look.TINT_TO
    nt.links.new(info.outputs['Random'], tint.inputs['Fac'])
    mul = nt.nodes.new('ShaderNodeMix')
    mul.data_type = 'RGBA'
    mul.blend_type = 'MULTIPLY'
    # Several of this node's sockets share a name, so pick by identifier
    sock = {s.identifier: s for s in (*mul.inputs, *mul.outputs)}
    sock['Factor_Float'].default_value = 1.0
    nt.links.new(hsv.outputs['Color'], sock['A_Color'])
    nt.links.new(tint.outputs['Color'], sock['B_Color'])
    nt.links.new(sock['Result_Color'], base)


# ---- movement

@bpy.app.handlers.persistent
def _show_frame(scene):
    """Move the particles to where they are on the current frame. Blender calls this on every frame."""
    # The same stretched time Blender uses for the Earth, Sun and camera, so they stay in step
    time = (scene.frame_current + scene.frame_subframe) * (scene.render.frame_map_old / scene.render.frame_map_new)
    dump = max(0.0, min(time - 1, len(_state['files']) - 1))  # 2.5 = halfway between the third and fourth dump
    if dump == _state['shown']:
        return
    mesh = bpy.data.objects[POINTS_OBJECT].data
    mesh.vertices.foreach_set('co', _positions(dump).astype(np.float32).ravel())
    mesh.attributes[PRESENT_ATTR].data.foreach_set('value', _load(int(dump))[2])
    mesh.update()
    _state['shown'] = dump


def _positions(dump):
    """Particle positions at a dump, or on the smooth curve between two (preprocess/smooth_motion.py)."""
    k = int(dump)
    pos, handle, _ = _load(k)
    if dump == k:
        return pos
    next_pos, next_handle, _ = _load(k + 1)
    return bezier_evaluate(pos, handle, next_pos, next_handle, dump - k)


def _load(k):
    """(positions, curve handles, present) for dump k. Keeps the last few in memory."""
    loaded = _state['loaded']
    if k not in loaded:
        d = np.load(_state['files'][k])
        loaded[k] = (d['pos'].astype(np.float64), d['handle'].astype(np.float64), d['present'])
        if len(loaded) > 4:
            loaded.popitem(last=False)
    loaded.move_to_end(k)
    return loaded[k]
