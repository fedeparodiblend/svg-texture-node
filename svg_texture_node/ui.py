# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

__all__ = (
    "classes",
    "register",
    "unregister",
)

import os

import bpy
from bpy.types import Menu
from bl_ui import node_add_menu

from .node_utils import (
    NODE_IDNAME,
    svg_texture_nodes,
)

KEYMAP_TIMER_INTERVAL = 1.0

_keymap_items = []


class NODE_MT_svg_texture_browse(Menu):
    bl_label = "Browse SVG Textures"
    bl_description = "Choose a vector file that is already used in this blend file"

    def draw(self, context):
        layout = self.layout
        node_active = getattr(context, "svg_texture_node", None)
        if node_active is None:
            return

        # Different nodes can refer to the same file with absolute and relative paths.
        filepaths = {
            os.path.normpath(bpy.path.abspath(node.filepath)): node.filepath
            for node in svg_texture_nodes() if node.filepath
        }
        if not filepaths:
            layout.label(text="No SVG textures in this file")
            return

        names = [os.path.basename(filepath) for filepath in filepaths]
        # Choose the file directly instead of opening the file browser.
        layout.operator_context = 'EXEC_DEFAULT'
        for filepath_abs in sorted(filepaths, key=lambda filepath: os.path.basename(filepath).casefold()):
            name = os.path.basename(filepath_abs)
            props = layout.operator(
                "node.svg_texture_open",
                text=name if names.count(name) == 1 else filepath_abs,
                icon='IMAGE_DATA',
                translate=False,
            )
            props.filepath = filepath_abs
            props.uid = node_active.node_tree.session_uid


def _add_menu_draw(self, _context):
    node_add_menu.AddNodeMenu.node_operator(self.layout, NODE_IDNAME)


def _context_menu_draw(self, context):
    if any(node.bl_idname == NODE_IDNAME for node in context.selected_nodes or ()):
        self.layout.separator()
        self.layout.operator("node.svg_texture_convert")


def _keymap_register():
    keymap = bpy.context.window_manager.keyconfigs.addon.keymaps.new(name="Node Editor", space_type='NODE_EDITOR')
    keymap_item = keymap.keymap_items.new("node.svg_texture_add_mapping", 'T', 'PRESS', ctrl=True)
    _keymap_items.append((keymap, keymap_item))


def _keymap_unregister():
    for keymap, keymap_item in _keymap_items:
        keymap.keymap_items.remove(keymap_item)
    _keymap_items.clear()


def _keymap_timer():
    # The last registered shortcut has priority, so this must be registered after the one from Node Wrangler,
    # which can be enabled at any time.
    use_keymap = "node_wrangler" in bpy.context.preferences.addons
    if use_keymap != bool(_keymap_items):
        if use_keymap:
            _keymap_register()
        else:
            _keymap_unregister()
    return KEYMAP_TIMER_INTERVAL


def register():
    bpy.types.NODE_MT_category_shader_texture.append(_add_menu_draw)
    bpy.types.NODE_MT_context_menu.append(_context_menu_draw)
    if not bpy.app.background:
        bpy.app.timers.register(_keymap_timer, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_keymap_timer):
        bpy.app.timers.unregister(_keymap_timer)
    _keymap_unregister()

    bpy.types.NODE_MT_category_shader_texture.remove(_add_menu_draw)
    bpy.types.NODE_MT_context_menu.remove(_context_menu_draw)


classes = (
    NODE_MT_svg_texture_browse,
)
