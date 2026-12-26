# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

__all__ = (
    "classes",
)

import bpy
from bpy.types import (
    Image,
    ShaderNodeCustomGroup,
)
from bpy.props import (
    BoolProperty,
    EnumProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from . import image_sync
from .node_utils import (
    NODE_IDNAME,
    image_node_find,
    image_tree_create,
    is_vector_image,
)
from .preferences import (
    preferences_get,
    resolution_items,
)

# The size limit of textures on most GPUs.
RESOLUTION_MAX = 16384

COLORSPACE_DEFAULT = "sRGB"

resolution_custom_items = (
    *resolution_items,
    ('CUSTOM', "Custom", "Choose the number of pixels on the longest side"),
)


def _node_update(_self, _context):
    image_sync.tag_update()


def _image_poll(_self, image):
    return is_vector_image(image)


def _page_transform(self, value, _value_prev, _is_set):
    return min(value, self.page_count) if self.page_count else value


# Python must keep a reference to the strings of dynamic enums.
_colorspace_items = []


def _colorspace_items_get(_self, _context):
    # The available color spaces depend on the OpenColorIO configuration.
    if not _colorspace_items:
        prop = bpy.types.ColorManagedInputColorspaceSettings.bl_rna.properties["name"]
        _colorspace_items[:] = [
            (item.identifier, item.name, item.description, i) for i, item in enumerate(prop.enum_items)
        ]
    return _colorspace_items


def _colorspace_index(name):
    items = _colorspace_items_get(None, None)
    return next((i for i, item in enumerate(items) if item[0] == name), None)


# Store the name, as the index is only valid for the current configuration.
def _colorspace_get(self):
    index = _colorspace_index(self.colorspace_name)
    if index is None:
        index = _colorspace_index(COLORSPACE_DEFAULT)
    return index or 0


def _colorspace_set(self, value):
    self.colorspace_name = _colorspace_items_get(None, None)[value][0]


class ShaderNodeTexSVG(ShaderNodeCustomGroup):
    """Sample a vector file as an image texture"""
    bl_idname = NODE_IDNAME
    bl_label = "SVG Texture"
    bl_width_default = 240
    bl_width_min = 160

    image: PointerProperty(
        name="Image",
        description="SVG, PDF, or PDF-compatible AI file to use as an image",
        type=Image,
        poll=_image_poll,
        update=_node_update,
    )
    page: IntProperty(
        name="Page",
        description="Page or artboard to use",
        min=1,
        default=1,
        options=set(),
        update=_node_update,
        set_transform=_page_transform,
    )
    resolution_viewport: EnumProperty(
        name="Resolution Viewport",
        description="Size of the image on its longest side in the 3D viewport",
        items=resolution_custom_items,
        default='2048',
        options=set(),
        update=_node_update,
    )
    resolution_viewport_custom: IntProperty(
        name="Custom Resolution Viewport",
        description="Number of pixels on the longest side in the 3D viewport",
        min=1,
        max=RESOLUTION_MAX,
        default=2048,
        subtype='PIXEL',
        options=set(),
        update=_node_update,
    )
    resolution_render: EnumProperty(
        name="Resolution Render",
        description="Size of the image on its longest side in final renders",
        items=resolution_custom_items,
        default='2048',
        options=set(),
        update=_node_update,
    )
    resolution_render_custom: IntProperty(
        name="Custom Resolution Render",
        description="Number of pixels on the longest side in final renders",
        min=1,
        max=RESOLUTION_MAX,
        default=2048,
        subtype='PIXEL',
        options=set(),
        update=_node_update,
    )
    colorspace: EnumProperty(
        name="Color Space",
        description="Color space of the image, to convert to and from the working color space",
        items=_colorspace_items_get,
        options=set(),
        get=_colorspace_get,
        set=_colorspace_set,
        update=_node_update,
    )
    use_pack: BoolProperty(
        name="Pack Rasterized Image",
        description=(
            "Store the rasterized image in the blend file, instead of in a directory next to it. "
            "The Cycles texture cache is only available for images that are not packed"
        ),
        default=True,
        options=set(),
        update=_node_update,
    )

    # Runtime data, stored to avoid rasterizing again when loading a file.
    colorspace_name: StringProperty(options={'HIDDEN'})
    digest: StringProperty(options={'HIDDEN'})
    page_count: IntProperty(options={'HIDDEN'})
    image_viewport: PointerProperty(type=Image, options={'HIDDEN'})
    image_render: PointerProperty(type=Image, options={'HIDDEN'})

    def resolution_viewport_get(self):
        if self.resolution_viewport == 'CUSTOM':
            return self.resolution_viewport_custom
        return int(self.resolution_viewport)

    def resolution_render_get(self):
        if self.resolution_render == 'CUSTOM':
            return self.resolution_render_custom
        return int(self.resolution_render)

    def init(self, _context):
        self.node_tree = image_tree_create()
        if (prefs := preferences_get()) is not None:
            with image_sync.updates_disabled():
                self.resolution_viewport = prefs.resolution_viewport
                self.resolution_render = prefs.resolution_render
                self.use_pack = prefs.use_pack

    def copy(self, node):
        if node.node_tree is not None:
            self.node_tree = node.node_tree.copy()

    def free(self):
        # Blender doesn't release the data used by custom properties of removed nodes.
        self.image = None
        self.image_viewport = None
        self.image_render = None

    def draw_label(self):
        return self.image.name if self.image is not None else self.bl_label

    def draw_buttons(self, _context, layout):
        row = layout.row(align=True)
        row.context_pointer_set("svg_texture_node", self)
        row.template_ID(self, "image", open="node.svg_texture_open")
        if self.image is None:
            return
        row.operator("node.svg_texture_reload", text="", icon='FILE_REFRESH')

        if (error := image_sync.error_get(self)) is not None:
            row = layout.row()
            row.alert = True
            row.label(text=error, icon='ERROR')

        if self.page_count > 1:
            layout.prop(self, "page", text="Page {:d} (of {:d})".format(self.page, self.page_count))

        image_node = image_node_find(self.node_tree)
        if image_node is not None:
            col = layout.column()
            col.prop(image_node, "interpolation", text="")
            col.prop(image_node, "projection", text="")
            if image_node.projection == 'BOX':
                col.prop(image_node, "projection_blend", text="Blend")
            col.prop(image_node, "extension", text="")

        def prop_split(prop, text):
            split = layout.split(factor=0.4)
            split.label(text=text)
            split.prop(self, prop, text="")

        prop_split("resolution_viewport", "Viewport")
        if self.resolution_viewport == 'CUSTOM':
            prop_split("resolution_viewport_custom", "")
        prop_split("resolution_render", "Render")
        if self.resolution_render == 'CUSTOM':
            prop_split("resolution_render_custom", "")
        prop_split("colorspace", "Color Space")

    def draw_buttons_ext(self, context, layout):
        self.draw_buttons(context, layout)
        if self.image is None:
            return

        is_packed = self.image.packed_file is not None
        row = layout.row(align=True)
        row.context_pointer_set("edit_image", self.image)
        if is_packed:
            row.operator("image.unpack", text="", icon='PACKAGE').id = self.image.name
        else:
            row.operator("image.pack", text="", icon='UGLYPACKAGE')
        sub = row.row(align=True)
        sub.enabled = not is_packed
        sub.prop(self.image, "filepath", text="")

        layout.prop(self, "use_pack")
        if image_sync.is_pending(self):
            layout.label(text="Rasterizing...", icon='SORTTIME')
        elif self.image_viewport is not None:
            layout.label(text="{:d} x {:d} px".format(*self.image_viewport.size), icon='IMAGE_DATA')
        layout.operator("node.svg_texture_convert")


classes = (
    ShaderNodeTexSVG,
)
