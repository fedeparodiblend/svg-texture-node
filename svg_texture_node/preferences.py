# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

__all__ = (
    "classes",
    "preferences_get",
    "resolution_items",
)

import bpy
from bpy.types import AddonPreferences
from bpy.props import (
    BoolProperty,
    EnumProperty,
)

from . import image_sync

resolution_items = (
    ('512', "512 px", "512 pixels on the longest side"),
    ('1024', "1K", "1024 pixels on the longest side"),
    ('2048', "2K", "2048 pixels on the longest side"),
    ('4096', "4K", "4096 pixels on the longest side"),
    ('8192', "8K", "8192 pixels on the longest side"),
)


class SVGTexturePreferences(AddonPreferences):
    bl_idname = __package__

    resolution_viewport: EnumProperty(
        name="Resolution Viewport",
        description="Size of the image in the 3D viewport, for new nodes",
        items=resolution_items,
        default='2048',
    )
    resolution_render: EnumProperty(
        name="Render",
        description="Size of the image in final renders, for new nodes",
        items=resolution_items,
        default='2048',
    )
    use_pack: BoolProperty(
        name="Pack Rasterized Images",
        description="Store rasterized images in the blend file, for new nodes",
        default=True,
    )

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        layout.label(text="New Nodes")
        col = layout.column(align=True)
        col.prop(self, "resolution_viewport")
        col.prop(self, "resolution_render")
        layout.prop(self, "use_pack")

        layout.separator()
        row = layout.row()
        row.label(text="Temporary Images: {:.1f} MB".format(image_sync.cache_size_get() / (1024 * 1024)))
        row.operator("preferences.svg_texture_cache_clear")


def preferences_get():
    """
    Return None when the add-on was enabled without adding it to the preferences.
    """
    addon = bpy.context.preferences.addons.get(__package__)
    return addon.preferences if addon is not None else None


classes = (
    SVGTexturePreferences,
)
