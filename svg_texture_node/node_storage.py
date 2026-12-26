# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Store SVG texture nodes as regular node groups in blend files, so they keep working without this extension.
"""

__all__ = (
    "nodes_restore",
    "nodes_store",
)

import bpy

from . import image_sync
from .node_utils import (
    NODE_IDNAME,
    node_replace,
    shader_node_trees,
    svg_texture_nodes,
)

# Custom property of node groups with the settings of the SVG texture node.
SETTINGS_KEY = "svg_texture"

# Custom property of node groups with the label they got when they were stored.
LABEL_KEY = "svg_texture_label"

# The number of pages comes first, as it limits the page.
SETTINGS = (
    "page_count",
    "page",
    "image",
    "resolution_viewport",
    "resolution_viewport_custom",
    "resolution_render",
    "resolution_render_custom",
    "colorspace_name",
    "use_pack",
    "digest",
    "image_viewport",
    "image_render",
)


def _node_store(node):
    group = node.id_data.nodes.new("ShaderNodeGroup")
    group.node_tree = node.node_tree
    settings = {name: getattr(node, name) for name in SETTINGS}
    group[SETTINGS_KEY] = {name: value for name, value in settings.items() if value is not None}

    label = node.label
    label_default = node.draw_label()
    node_replace(node, group)
    if not label:
        group.label = group[LABEL_KEY] = label_default


def _node_restore(group, uids_used):
    settings = group[SETTINGS_KEY].to_dict()
    tree = group.node_tree
    # Without the extension, duplicated nodes share their node tree.
    if tree.session_uid in uids_used or not tree.is_editable:
        tree = tree.copy()
    uids_used.add(tree.session_uid)

    node = group.id_data.nodes.new(NODE_IDNAME)
    tree_unused = node.node_tree
    node.node_tree = tree
    bpy.data.node_groups.remove(tree_unused)
    for name in SETTINGS:
        if name in settings:
            try:
                setattr(node, name, settings[name])
            except TypeError:
                # Written by another version of the extension, keep the default.
                pass

    # Removing the node doesn't release the images used by its custom properties.
    del group[SETTINGS_KEY]
    if group.label == group.get(LABEL_KEY):
        group.label = ""
    node_replace(group, node)
    return node


def nodes_store():
    """
    Replace SVG texture nodes by node groups.
    """
    with image_sync.updates_disabled():
        for node in svg_texture_nodes():
            if node.node_tree is not None:
                _node_store(node)


def nodes_restore():
    """
    Replace node groups by the SVG texture nodes they were created from, and return these nodes.
    """
    groups = [
        node for node_tree in shader_node_trees() for node in node_tree.nodes
        if node.bl_idname == "ShaderNodeGroup" and SETTINGS_KEY in node and node.node_tree is not None
    ]
    if not groups:
        return []

    uids_used = {node.node_tree.session_uid for node in svg_texture_nodes() if node.node_tree is not None}
    with image_sync.updates_disabled():
        return [_node_restore(group, uids_used) for group in groups]
