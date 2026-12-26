# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Use the images of SVG texture nodes as the active image.

Blender looks for the active image of a material in Image Texture nodes, including those inside of node groups.
Custom node groups are skipped, even though they contain an Image Texture node as well (see `node_get_active` in
`node_shader_util.cc`). There is no way to change this from Python, so each use of the active image is handled here:

- Image editors display it: Set their image when a node is activated, and pin it in edit mode.
- UV operators use its aspect ratio: Add a temporary Image Texture node in edit mode, the UV reference.

Most of this module can be removed once Blender supports custom node groups in `node_get_active`.
"""

__all__ = (
    "image_replace",
    "register",
    "reset",
    "suspend",
    "tag_uv_references",
    "unregister",
    "update",
)

import bpy

from .node_utils import (
    NODE_IDNAME,
    UV_REFERENCE_KEY,
    is_rendering,
    is_vector_image,
    shader_node_trees,
    svg_texture_nodes,
    uv_reference_find,
)

TIMER_INTERVAL = 0.1

# Custom property of UV references with the name of the texture to activate once they are removed.
TEXTURE_PREV_KEY = "svg_texture_prev"

# Identifiers of the active node and its image, by address of the node trees that are open in an editor.
_active_prev = {}

# Identifiers of the SVG texture node that was active last, by address of the node tree.
_texture_last = {}

# Identifiers of the images that were pinned by this module, by address of the editor.
_pinned = {}

# Identifiers of the SVG texture nodes that need a UV reference, or None to look for outdated ones.
_uv_reference_uids = None


# -----------------------------------------------------------------------------
# Image Editors

def _image_editors(window):
    for area in window.screen.areas:
        for space in area.spaces:
            if space.type != 'IMAGE_EDITOR':
                continue
            # Same exceptions as Blender, when an Image Texture node is activated.
            if space.use_image_pin and not _is_pinned(space):
                continue
            if space.image is not None and space.image.type in {'RENDER_RESULT', 'COMPOSITING'}:
                continue
            yield space


def _is_pinned(space):
    """
    True when the image was pinned by this module and not changed since then.
    """
    uid = _pinned.get(space.as_pointer())
    if uid is None or not space.use_image_pin:
        return False
    # The image is unset when it was removed.
    return space.image is None or space.image.session_uid == uid


def _image_set(space, image, *, use_pin=False):
    # Changing the image of a UV editor also pins it.
    if space.image != image:
        space.image = image
    if space.use_image_pin != use_pin:
        space.use_image_pin = use_pin
    if use_pin:
        _pinned[space.as_pointer()] = image.session_uid
    else:
        _pinned.pop(space.as_pointer(), None)


def image_replace(image, image_new):
    """
    Display another image in the editors that use the given one.
    """
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            for space in area.spaces:
                if space.type != 'IMAGE_EDITOR' or space.image != image:
                    continue
                use_pin = space.use_image_pin
                is_pinned = _is_pinned(space)
                space.image = image_new
                space.use_image_pin = use_pin
                if is_pinned and image_new is not None:
                    _pinned[space.as_pointer()] = image_new.session_uid


def _pins_release():
    """
    Unpin the images that were pinned by this module.
    """
    for window in bpy.context.window_manager.windows:
        for space in _image_editors(window):
            if _is_pinned(space):
                space.use_image_pin = False
    _pinned.clear()


# -----------------------------------------------------------------------------
# Active Node

def _active_texture_find(node_tree):
    """
    Find the active texture like Blender does, but including SVG texture nodes.
    """
    nodes = [node for node in node_tree.nodes if UV_REFERENCE_KEY not in node]
    key = node_tree.as_pointer()
    node = node_tree.nodes.active
    if node is not None and UV_REFERENCE_KEY not in node:
        if node.bl_idname == NODE_IDNAME and node.node_tree is not None:
            _texture_last[key] = node.node_tree.session_uid
            return node
        if node.bl_idname in {"ShaderNodeTexImage", "ShaderNodeTexEnvironment"}:
            _texture_last.pop(key, None)
            return node
        if node.bl_idname == "ShaderNodeGroup" and node.node_tree is not None:
            if (texture := _active_texture_find(node.node_tree)) is not None:
                return texture

    # Textures stay active when activating other types of nodes.
    svg_textures = [node for node in nodes if node.bl_idname == NODE_IDNAME and node.node_tree is not None]
    for node in svg_textures:
        if node.node_tree.session_uid == _texture_last.get(key):
            return node
    for node in nodes:
        if node.show_texture:
            return node
    return svg_textures[0] if svg_textures else None


def _node_trees_open():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            space = area.spaces.active
            if space.type == 'NODE_EDITOR' and space.tree_type == "ShaderNodeTree" and space.edit_tree is not None:
                yield space.edit_tree


def _active_nodes_update():
    """
    Update image editors when a SVG texture node was activated, or when the image of the active one changed.
    """
    active = {}
    for node_tree in _node_trees_open():
        key = node_tree.as_pointer()
        if key in active:
            continue
        _active_texture_find(node_tree)
        node = node_tree.nodes.active
        if node is None or node.bl_idname != NODE_IDNAME or node.node_tree is None:
            active[key] = None
            continue

        image = node.image_viewport
        active[key] = (node.node_tree.session_uid, image.session_uid if image is not None else 0)
        # Opening a node tree doesn't change the active image.
        if image is None or key not in _active_prev or active[key] == _active_prev[key]:
            continue
        for window in bpy.context.window_manager.windows:
            for space in _image_editors(window):
                _image_set(space, image)

    _active_prev.clear()
    _active_prev.update(active)


def _edit_mode_image_get(window):
    """
    The image of the SVG texture node that is active in the edited mesh, if any.
    """
    ob = window.view_layer.objects.active
    if ob is None or ob.type != 'MESH' or ob.mode != 'EDIT':
        return None
    material = ob.active_material
    if material is None or material.node_tree is None:
        return None
    node = _active_texture_find(material.node_tree)
    return node.image_viewport if node is not None and node.bl_idname == NODE_IDNAME else None


def _uv_editors_update():
    """
    In edit mode, Blender replaces the image of UV editors by the active one unless it is pinned.
    """
    for window in bpy.context.window_manager.windows:
        image = _edit_mode_image_get(window)
        for space in _image_editors(window):
            if image is not None and space.mode == 'UV':
                _image_set(space, image, use_pin=True)
            elif _is_pinned(space):
                _image_set(space, space.image)


def _vector_images_replace():
    """
    Blender can't display vector files, use the image of a node when one is chosen in an editor.
    """
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            for space in area.spaces:
                if space.type != 'IMAGE_EDITOR' or space.image is None or not is_vector_image(space.image):
                    continue
                nodes = [
                    node for node in svg_texture_nodes()
                    if node.image == space.image and node.image_viewport is not None
                ]
                if nodes:
                    # Prefer the active node, as others can use a different page.
                    node = next((node for node in nodes if node == node.id_data.nodes.active), nodes[0])
                    image_replace(space.image, node.image_viewport)


# -----------------------------------------------------------------------------
# UV References
#
# Operators like Unwrap or Project from View correct the aspect ratio of the active image. They only find it in the
# nodes of the material, regardless of the image in the UV editor. Without a reference they handle the image as square,
# or use the aspect ratio of an unrelated Image Texture node.
#
# The reference is an unlinked Image Texture node with the same image, so it doesn't change the material.
# It only exists in edit mode, as this is where these operators are used. It is visible on purpose: Nodes can't be
# hidden, and moving it out of sight would affect operators like View All.

def _texture_activate(node):
    # The active texture is kept when activating a node that is not a texture for Blender.
    nodes = node.id_data.nodes
    node_active = nodes.active
    nodes.active = node
    nodes.active = node_active


def _uv_reference_create(node):
    node_tree = node.id_data
    texture_prev = next((node_iter for node_iter in node_tree.nodes if node_iter.show_texture), None)

    reference = node_tree.nodes.new("ShaderNodeTexImage")
    reference[UV_REFERENCE_KEY] = node.node_tree.session_uid
    if texture_prev is not None:
        reference[TEXTURE_PREV_KEY] = texture_prev.name
    reference.image = node.image_viewport
    reference.label = "UV Reference"
    reference.hide = True
    reference.select = False
    return reference


def _uv_reference_remove(reference):
    nodes = reference.id_data.nodes
    texture_prev = nodes.get(reference.get(TEXTURE_PREV_KEY, ""))
    if texture_prev is not None and reference.show_texture:
        _texture_activate(texture_prev)
    nodes.remove(reference)


def _uv_references_clean(nodes):
    """
    Remove all UV references, except for one for each of the given nodes.
    """
    references_used = [uv_reference_find(node) for node in nodes]
    for node_tree in shader_node_trees():
        for reference in [node for node in node_tree.nodes if UV_REFERENCE_KEY in node]:
            if reference not in references_used:
                _uv_reference_remove(reference)


def _edit_mode_materials():
    for window in bpy.context.window_manager.windows:
        ob = window.view_layer.objects.active
        if ob is None or ob.type != 'MESH' or ob.mode != 'EDIT':
            continue
        with bpy.context.temp_override(window=window):
            objects = bpy.context.objects_in_mode
        for ob in objects:
            for slot in ob.material_slots:
                if slot.material is not None and slot.material.node_tree is not None:
                    yield slot.material


def _uv_references_update():
    global _uv_reference_uids

    if is_rendering():
        return

    nodes = {}
    for material in _edit_mode_materials():
        node = _active_texture_find(material.node_tree)
        if node is None or node.bl_idname != NODE_IDNAME or not node.id_data.is_editable:
            continue
        image = node.image_viewport
        if image is not None and image.size[0] != image.size[1]:
            nodes[node.node_tree.session_uid] = node

    if _uv_reference_uids != nodes.keys():
        _uv_references_clean(nodes.values())
        _uv_reference_uids = set(nodes)

    for node in nodes.values():
        reference = uv_reference_find(node)
        if reference is None:
            reference = _uv_reference_create(node)
        if not reference.show_texture:
            _texture_activate(reference)
        if reference.parent != node.parent:
            reference.parent = node.parent
        location = (node.location.x, node.location.y + 40.0)
        if reference.location[:] != location:
            reference.location = location


def tag_uv_references():
    """
    Look for outdated UV references, that can come back when undoing or loading a file.
    """
    global _uv_reference_uids
    _uv_reference_uids = None


# -----------------------------------------------------------------------------
# Updates

def update():
    _vector_images_replace()
    _active_nodes_update()
    _uv_editors_update()
    _uv_references_update()


def suspend():
    """
    Remove temporary changes from the current file, until the next update.
    """
    _pins_release()
    if not is_rendering():
        _uv_references_clean(())
    tag_uv_references()


def reset():
    _active_prev.clear()
    _texture_last.clear()
    _pinned.clear()
    tag_uv_references()


def _timer():
    update()
    return TIMER_INTERVAL


def register():
    reset()
    if not bpy.app.background:
        bpy.app.timers.register(_timer, persistent=True)


def unregister():
    suspend()
    if bpy.app.timers.is_registered(_timer):
        bpy.app.timers.unregister(_timer)
