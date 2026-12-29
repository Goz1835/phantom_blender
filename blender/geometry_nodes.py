"""Geometry Nodes setup that places one sphere on every particle, scaled by its radius."""

import bpy

RADIUS_ATTR = "radius"


def _new_group_socket(group, name, in_out, socket_type):
    """Create a node-group interface socket across Blender 3.x and 4.x."""
    if hasattr(group, "interface"):  # Blender 4.0+
        return group.interface.new_socket(
            name=name, in_out=in_out, socket_type=socket_type
        )
    collection = group.inputs if in_out == "INPUT" else group.outputs
    return collection.new(socket_type, name)


def build_geometry_nodes(point_obj, instance_obj):
    """Instance on Points, scaled by the per-point ``radius`` attribute."""
    group = bpy.data.node_groups.new("InstanceOnPoints", "GeometryNodeTree")
    _new_group_socket(group, "Geometry", "INPUT", "NodeSocketGeometry")
    _new_group_socket(group, "Geometry", "OUTPUT", "NodeSocketGeometry")

    nodes, links = group.nodes, group.links
    n_in = nodes.new("NodeGroupInput")
    n_in.location = (-600, 0)
    n_out = nodes.new("NodeGroupOutput")
    n_out.location = (400, 0)

    n_attr = nodes.new("GeometryNodeInputNamedAttribute")
    n_attr.location = (-600, -220)
    n_attr.data_type = "FLOAT"
    n_attr.inputs["Name"].default_value = RADIUS_ATTR

    n_objinfo = nodes.new("GeometryNodeObjectInfo")
    n_objinfo.location = (-600, -420)
    n_objinfo.inputs["Object"].default_value = instance_obj
    # Local space keeps the instance mesh at unit scale regardless of where the
    # source object sits.
    n_objinfo.transform_space = "RELATIVE"

    n_iop = nodes.new("GeometryNodeInstanceOnPoints")
    n_iop.location = (0, 0)

    links.new(n_in.outputs[0], n_iop.inputs["Points"])
    links.new(n_objinfo.outputs["Geometry"], n_iop.inputs["Instance"])
    # Float -> Vector implicit conversion gives uniform scale.
    links.new(n_attr.outputs["Attribute"], n_iop.inputs["Scale"])
    links.new(n_iop.outputs["Instances"], n_out.inputs[0])

    modifier = point_obj.modifiers.new("InstanceOnPointsGN", "NODES")
    modifier.node_group = group
    return group, modifier
