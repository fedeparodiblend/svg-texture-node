# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

__all__ = (
    "VECTOR_EXTENSIONS",
    "image_node_find",
    "image_tree_create",
    "is_rendering",
    "is_vector_image",
    "node_replace",
    "shader_node_trees",
    "svg_texture_node_find",
    "svg_texture_nodes",
    "uv_reference_find",
)

import bpy

NODE_IDNAME = "ShaderNodeTexSVG"

VECTOR_EXTENSIONS = (".svg", ".svgz", ".pdf", ".ai", ".ait")

# Custom property of temporary Image Texture nodes with the identifier of the SVG texture node they stand for,
# see `active_image.py`.
UV_REFERENCE_KEY = "svg_texture_uid"


def is_rendering():
    """
    True while rendering or baking, nodes can't be added or removed as they are used from another thread.
    """
    return bpy.app.is_job_running('RENDER') or bpy.app.is_job_running('OBJECT_BAKE')


def is_vector_image(image):
    """
    True for images that refer to a vector file. Blender can't display these, but it manages their path and packed file.
    """
    return image.source == 'FILE' and image.filepath.lower().endswith(VECTOR_EXTENSIONS)


def shader_node_trees():
    data = bpy.data
    for id_data in (*data.materials, *data.worlds, *data.lights, *data.linestyles):
        if id_data.is_editable and id_data.node_tree is not None:
            yield id_data.node_tree
    for node_tree in data.node_groups:
        if node_tree.is_editable and node_tree.bl_idname == "ShaderNodeTree":
            yield node_tree


def svg_texture_nodes():
    """
    Editable SVG texture nodes, linked ones keep the image they were saved with.
    """
    return [node for node_tree in shader_node_trees() for node in node_tree.nodes if node.bl_idname == NODE_IDNAME]


def svg_texture_node_find(uid):
    """
    Find a node by the `session_uid` of its internal node tree, which is never shared between nodes.
    """
    return next(
        (node for node in svg_texture_nodes() if node.node_tree is not None and node.node_tree.session_uid == uid),
        None,
    )


def image_node_find(tree):
    if tree is None:
        return None
    return next((node for node in tree.nodes if node.bl_idname == "ShaderNodeTexImage"), None)


def uv_reference_find(node):
    """
    Find the temporary Image Texture node that stands for a SVG texture node.
    """
    uid = node.node_tree.session_uid
    return next((node_iter for node_iter in node.id_data.nodes if node_iter.get(UV_REFERENCE_KEY) == uid), None)


def node_replace(node, node_new):
    """
    Replace a node by another one from the same node tree, that has sockets with the same names.
    """
    node_tree = node.id_data
    links = node_tree.links

    # The location is relative to the parent.
    for attr in (
            "parent", "location", "width", "label", "color", "use_custom_color", "mute", "hide",
            "show_options", "show_preview", "show_texture", "select",
    ):
        setattr(node_new, attr, getattr(node, attr))

    for sockets, sockets_new in ((node.inputs, node_new.inputs), (node.outputs, node_new.outputs)):
        for socket in sockets:
            socket_new = sockets_new.get(socket.name)
            if socket_new is None:
                continue
            for link in list(socket.links):
                is_muted = link.is_muted
                if socket.is_output:
                    link_new = links.new(socket_new, link.to_socket)
                else:
                    link_new = links.new(link.from_socket, socket_new)
                link_new.is_muted = is_muted
            socket_new.hide = socket.hide

    is_active = node_tree.nodes.active == node
    name = node.name
    node_tree.nodes.remove(node)
    node_new.name = name
    if is_active:
        node_tree.nodes.active = node_new


def image_tree_create():
    """
    Create the internal node tree of a SVG texture node.
    """
    # The period hides it from the user interface.
    tree = bpy.data.node_groups.new(".SVG Texture", "ShaderNodeTree")
    tree.color_tag = 'TEXTURE'

    interface = tree.interface
    interface.new_socket("Color", in_out='OUTPUT', socket_type="NodeSocketColor")
    interface.new_socket("Alpha", in_out='OUTPUT', socket_type="NodeSocketFloat")
    socket = interface.new_socket("Vector", in_out='INPUT', socket_type="NodeSocketVector")
    socket.hide_value = True

    nodes = tree.nodes
    links = tree.links

    group_input = nodes.new("NodeGroupInput")
    texture_coordinate = nodes.new("ShaderNodeTexCoord")
    length = nodes.new("ShaderNodeVectorMath")
    length.operation = 'LENGTH'
    is_unlinked = nodes.new("ShaderNodeMath")
    is_unlinked.operation = 'COMPARE'
    is_unlinked.inputs[1].default_value = 0.0
    is_unlinked.inputs[2].default_value = 0.0
    mix = nodes.new("ShaderNodeMix")
    mix.data_type = 'VECTOR'
    image = nodes.new("ShaderNodeTexImage")
    group_output = nodes.new("NodeGroupOutput")

    # Unlike the Image Texture node, groups can't tell when an input is unlinked.
    # Detect the default value instead, to fall back to the UV map.
    mix_inputs = {socket.identifier: socket for socket in mix.inputs}
    mix_outputs = {socket.identifier: socket for socket in mix.outputs}
    links.new(group_input.outputs["Vector"], length.inputs[0])
    links.new(length.outputs["Value"], is_unlinked.inputs[0])
    links.new(is_unlinked.outputs[0], mix_inputs["Factor_Float"])
    links.new(group_input.outputs["Vector"], mix_inputs["A_Vector"])
    links.new(texture_coordinate.outputs["UV"], mix_inputs["B_Vector"])
    links.new(mix_outputs["Result_Vector"], image.inputs["Vector"])
    links.new(image.outputs["Color"], group_output.inputs["Color"])
    links.new(image.outputs["Alpha"], group_output.inputs["Alpha"])

    return tree
