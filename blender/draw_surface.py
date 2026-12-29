"""Surface style: draw a mesh around the body, plus loose particles as small spheres.

render_headless.py calls build(). Colours are in settings/look.py.
"""
import glob
import hashlib
import json
import os

import bpy
import numpy as np

import scene_setup
from settings import look

RADIUS_ATTR = 'radius'

# What the frame handler needs while Blender renders. Set by build().
_state = {}


def build(manifest_path, *, camera='auto', fov=look.CAMERA_FOV):
    """Build the whole scene from stage 1's manifest.json."""
    with open(manifest_path, encoding='utf-8') as fh:
        manifest = json.load(fh)
    data_dir = os.path.dirname(os.path.abspath(manifest_path))
    bodies_dir = os.path.normpath(os.path.join(data_dir, manifest['bodies_dir']))
    frame_ids = manifest['frame_ids']

    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.frame_start = 1
    scene.frame_end = len(frame_ids)

    # One object per piece of the body, enough for the dump with the most pieces
    n_pieces = max(len(glob.glob(os.path.join(data_dir, 'meshes', f'{fid}_*.npz'))) for fid in frame_ids)
    material = _material('Surface_Rock', look.SURFACE_COLOUR)
    _state.update(data_dir=data_dir, frame_ids=frame_ids, shown=None,
                  pieces=[_make_piece(i, material) for i in range(n_pieces)], loose=_make_loose_particles())
    print(f'surface: up to {n_pieces} piece(s), {len(frame_ids)} dump(s)')

    has_planets = scene_setup.has_planets(bodies_dir)
    scene_setup.add_sun_lamp(has_planets, bodies_dir)
    earth = scene_setup.add_earth(has_planets, bodies_dir)
    scene_setup.add_sun_disk(has_planets, bodies_dir)
    scene_setup.keyframe_bodies(bodies_dir, len(frame_ids), has_planets, earth)

    def centre(i):
        return scene_setup.body_centre(np.load(os.path.join(data_dir, 'particles', f'{frame_ids[i]}.npz'))['pos'])

    scene_setup.add_camera(len(frame_ids), centre, earth, has_planets, camera=camera, fov=fov)
    bpy.app.handlers.frame_change_pre.append(_show_frame)
    scene.frame_set(scene.frame_start)


def _material(name, colour):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes['Principled BSDF']
    bsdf.inputs['Base Color'].default_value = colour
    bsdf.inputs['Roughness'].default_value = look.SURFACE_ROUGHNESS
    return mat


def _make_piece(i, material):
    mesh = bpy.data.meshes.new(f'Piece_{i:02d}')
    mesh.materials.append(material)
    obj = bpy.data.objects.new(f'Piece_{i:02d}', mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _make_loose_particles():
    """A point per loose particle, with a sphere on each. Points are filled in on every frame."""
    mesh = bpy.data.meshes.new('LooseParticles')
    obj = bpy.data.objects.new('LooseParticles', mesh)
    bpy.context.scene.collection.objects.link(obj)

    tree = bpy.data.node_groups.new('LooseParticles', 'GeometryNodeTree')
    tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    tree.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    nodes, links = tree.nodes, tree.links
    points = nodes.new('NodeGroupInput')
    out = nodes.new('NodeGroupOutput')
    sphere = nodes.new('GeometryNodeMeshIcoSphere')
    sphere.inputs['Radius'].default_value = 1.0
    sphere.inputs['Subdivisions'].default_value = look.LOOSE_PARTICLE_DETAIL
    radius = nodes.new('GeometryNodeInputNamedAttribute')
    radius.data_type = 'FLOAT'
    radius.inputs['Name'].default_value = RADIUS_ATTR
    material = nodes.new('GeometryNodeSetMaterial')
    material.inputs['Material'].default_value = _material('Loose_Rock', look.LOOSE_PARTICLE_COLOUR)
    place = nodes.new('GeometryNodeInstanceOnPoints')
    links.new(sphere.outputs['Mesh'], material.inputs['Geometry'])
    links.new(material.outputs['Geometry'], place.inputs['Instance'])
    links.new(points.outputs[0], place.inputs['Points'])
    links.new(radius.outputs['Attribute'], place.inputs['Scale'])
    links.new(place.outputs['Instances'], out.inputs[0])
    obj.modifiers.new('LooseParticles', 'NODES').node_group = tree
    return obj


@bpy.app.handlers.persistent
def _show_frame(scene):
    """Load the current dump's mesh and loose particles. Blender calls this on every frame."""
    i = scene.frame_current - 1
    if i == _state['shown'] or not 0 <= i < len(_state['frame_ids']):
        return
    fid = _state['frame_ids'][i]
    for k, obj in enumerate(_state['pieces']):
        _update_piece(obj, os.path.join(_state['data_dir'], 'meshes', f'{fid}_{k}.npz'))
    _update_loose_particles(_state['loose'].data, os.path.join(_state['data_dir'], 'loose', f'{fid}.npz'))
    _state['shown'] = i


def _update_piece(obj, path):
    obj.hide_viewport = obj.hide_render = not os.path.isfile(path)
    if obj.hide_render:  # this dump has fewer pieces
        return
    d = np.load(path)
    verts, faces = d['verts'], d['faces']
    mesh = obj.data
    # Rebuild unless the triangles are exactly the same. Comparing counts isn't enough: two
    # hulls with equally many corners also have equally many faces.
    key = hashlib.blake2b(np.ascontiguousarray(faces).tobytes(), digest_size=16).hexdigest()
    if mesh.get('faces_key') != key or len(mesh.vertices) != len(verts):
        mesh.clear_geometry()
        mesh.from_pydata([tuple(v) for v in verts], [], [tuple(f) for f in faces])
        if mesh.validate(verbose=False):
            print(f'WARNING: repaired invalid geometry in {os.path.basename(path)}')
        mesh['faces_key'] = key
    else:
        mesh.vertices.foreach_set('co', verts.ravel())
    mesh.update()


def _update_loose_particles(mesh, path):
    d = np.load(path)
    mesh.clear_geometry()
    mesh.vertices.add(len(d['pos']))
    mesh.vertices.foreach_set('co', d['pos'].ravel())
    radius = d['radius'] * np.float32(look.PARTICLE_SIZE)
    mesh.attributes.new(RADIUS_ATTR, 'FLOAT', 'POINT').data.foreach_set('value', radius)
    mesh.update()
