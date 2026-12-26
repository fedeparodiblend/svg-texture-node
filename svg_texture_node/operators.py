# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

__all__ = (
    "classes",
)

import os

import bpy
from bpy.types import (
    FileHandler,
    Operator,
    OperatorFileListElement,
)
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    IntProperty,
    StringProperty,
)

from . import (
    image_sync,
    raster_jobs,
)
from .node_utils import (
    NODE_IDNAME,
    VECTOR_EXTENSIONS,
    image_node_find,
    node_replace,
    svg_texture_node_find,
    svg_texture_nodes,
)

FILTER_GLOB = ";".join("*" + extension for extension in VECTOR_EXTENSIONS)


def _is_shader_editor(context):
    space = context.space_data
    return (
        (space is not None) and
        (space.type == 'NODE_EDITOR') and
        (space.tree_type == "ShaderNodeTree") and
        (space.edit_tree is not None) and
        space.edit_tree.is_editable
    )


def _image_load(operator, filepath):
    try:
        return bpy.data.images.load(image_sync.path_for_storage(filepath), check_existing=True)
    except RuntimeError as ex:
        operator.report({'ERROR'}, str(ex))
        return None


class NODE_OT_add_svg_texture(Operator):
    """Add vector files as image textures to the current node editor"""
    bl_idname = "node.add_svg_texture"
    bl_label = "Add SVG Texture"
    bl_options = {'REGISTER', 'UNDO'}

    directory: StringProperty(
        subtype='DIR_PATH',
        options={'HIDDEN', 'SKIP_SAVE'},
    )
    files: CollectionProperty(
        type=OperatorFileListElement,
        options={'HIDDEN', 'SKIP_SAVE'},
    )
    filter_glob: StringProperty(
        default=FILTER_GLOB,
        options={'HIDDEN'},
    )
    page: IntProperty(
        name="Page",
        description="Page or artboard to use",
        min=1,
        default=1,
        options={'SKIP_SAVE'},
    )

    @classmethod
    def poll(cls, context):
        return _is_shader_editor(context)

    def execute(self, context):
        filepaths = [os.path.join(self.directory, file.name) for file in self.files if file.name]
        if not filepaths:
            self.report({'WARNING'}, "No file selected")
            return {'CANCELLED'}
        images = [image for filepath in filepaths if (image := _image_load(self, filepath)) is not None]
        if not images:
            return {'CANCELLED'}

        space = context.space_data
        node_tree = space.edit_tree
        for node in node_tree.nodes:
            node.select = False

        x, y = space.cursor_location
        for image in images:
            node = node_tree.nodes.new(NODE_IDNAME)
            node.location = (x, y)
            node.select = True
            node_tree.nodes.active = node
            x += node.width + 40.0

            node.page = self.page
            node.image = image

        return {'FINISHED'}

    def invoke(self, context, event):
        context.space_data.cursor_location_from_region(event.mouse_region_x, event.mouse_region_y)
        # The files are already set when dropped from outside of Blender.
        if self.files:
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}


class NODE_OT_svg_texture_open(Operator):
    """Open a vector file"""
    bl_idname = "node.svg_texture_open"
    bl_label = "Open"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(
        subtype='FILE_PATH',
        options={'SKIP_SAVE'},
    )
    filter_glob: StringProperty(
        default=FILTER_GLOB,
        options={'HIDDEN'},
    )
    # The node is not part of the context once the file browser is closed.
    uid: IntProperty(
        options={'HIDDEN', 'SKIP_SAVE'},
    )

    def execute(self, context):
        node = svg_texture_node_find(self.uid)
        if node is None or not self.filepath:
            return {'CANCELLED'}
        image = _image_load(self, self.filepath)
        if image is None:
            return {'CANCELLED'}
        node.image = image
        return {'FINISHED'}

    def invoke(self, context, _event):
        node = getattr(context, "svg_texture_node", None)
        if node is None:
            return {'CANCELLED'}
        self.uid = node.node_tree.session_uid
        if node.image is not None:
            self.filepath = bpy.path.abspath(node.image.filepath, library=node.image.library)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}


class NODE_OT_svg_texture_reload(Operator):
    """Rasterize SVG textures again when their files changed, including packed ones"""
    bl_idname = "node.svg_texture_reload"
    bl_label = "Reload SVG Textures"
    bl_options = {'REGISTER'}

    def execute(self, _context):
        # Blender packs the file again, or keeps the packed one when the original is not available.
        for image in {node.image for node in svg_texture_nodes()} - {None}:
            if image.packed_file is not None and image.is_editable:
                image.reload()
        raster_jobs.errors_clear()
        image_sync.tag_update()
        return {'FINISHED'}


class NODE_OT_svg_texture_convert(Operator):
    """Replace SVG textures by Image Texture nodes, that don't depend on the vector file or this extension"""
    bl_idname = "node.svg_texture_convert"
    bl_label = "Convert to Image Texture"
    bl_options = {'REGISTER', 'UNDO'}

    use_all: BoolProperty(
        name="All",
        description="Convert every SVG texture in the file, instead of only the selected nodes",
        default=False,
        options={'SKIP_SAVE'},
    )

    @staticmethod
    def _node_convert(node):
        image_node = node.id_data.nodes.new("ShaderNodeTexImage")
        image_node.image = node.image_render

        image_node_src = image_node_find(node.node_tree)
        for attr in ("interpolation", "projection", "projection_blend", "extension"):
            setattr(image_node, attr, getattr(image_node_src, attr))
        node_replace(node, image_node)

    def execute(self, context):
        if self.use_all:
            nodes = svg_texture_nodes()
        elif _is_shader_editor(context):
            nodes = [
                node for node in context.space_data.edit_tree.nodes
                if node.bl_idname == NODE_IDNAME and node.select
            ]
        else:
            nodes = []

        nodes_ready = [
            node for node in nodes
            if node.image_render is not None and not image_sync.is_pending(node)
        ]
        for node in nodes_ready:
            self._node_convert(node)

        if len(nodes_ready) != len(nodes):
            self.report({'WARNING'}, "Some images are not available and were not converted")
        elif not nodes:
            self.report({'WARNING'}, "No SVG textures selected")
        return {'FINISHED'} if nodes_ready else {'CANCELLED'}


class NODE_OT_svg_texture_add_mapping(Operator):
    """Add Texture Coordinate and Mapping nodes to the selected SVG textures"""
    bl_idname = "node.svg_texture_add_mapping"
    bl_label = "Add Texture Mapping"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        # Extends the operator of Node Wrangler, which only knows about the textures included with Blender.
        return (
            ("node_wrangler" in context.preferences.addons) and
            _is_shader_editor(context) and
            any(node.bl_idname == NODE_IDNAME for node in context.selected_nodes)
        )

    def execute(self, context):
        node_tree = context.space_data.edit_tree
        nodes = node_tree.nodes
        links = node_tree.links

        nodes_svg_texture = [node for node in context.selected_nodes if node.bl_idname == NODE_IDNAME]
        has_other = len(nodes_svg_texture) != len(context.selected_nodes)
        for node in nodes_svg_texture:
            node.select = False
        if has_other:
            bpy.ops.node.nw_add_texture()

        nodes_free = [node for node in nodes_svg_texture if not node.inputs["Vector"].is_linked]
        for node in nodes_free:
            # Use the same layout as Node Wrangler.
            padding = 40.0
            mapping = nodes.new("ShaderNodeMapping")
            mapping.parent = node.parent
            mapping.location = (node.location.x - mapping.width - padding, node.location.y - padding)
            texture_coordinate = nodes.new("ShaderNodeTexCoord")
            texture_coordinate.parent = node.parent
            texture_coordinate.location = (
                mapping.location.x - texture_coordinate.width - padding,
                mapping.location.y,
            )
            links.new(texture_coordinate.outputs["UV"], mapping.inputs["Vector"])
            links.new(mapping.outputs["Vector"], node.inputs["Vector"])

        if not nodes_free and not has_other:
            self.report({'WARNING'}, "The selected SVG textures already have a vector input")
        return {'FINISHED'}


class PREFERENCES_OT_svg_texture_cache_clear(Operator):
    """Remove temporary images that are not used by the current file"""
    bl_idname = "preferences.svg_texture_cache_clear"
    bl_label = "Clear Cache"
    bl_options = {'INTERNAL'}

    def execute(self, _context):
        image_sync.cache_clear()
        return {'FINISHED'}


class NODE_FH_svg_texture(FileHandler):
    bl_idname = "NODE_FH_svg_texture"
    bl_label = "SVG texture"
    bl_import_operator = "node.add_svg_texture"
    bl_file_extensions = ";".join(VECTOR_EXTENSIONS)

    @classmethod
    def poll_drop(cls, context):
        return _is_shader_editor(context) and (context.region is not None) and (context.region.type == 'WINDOW')


classes = (
    NODE_FH_svg_texture,

    NODE_OT_add_svg_texture,
    NODE_OT_svg_texture_add_mapping,
    NODE_OT_svg_texture_convert,
    NODE_OT_svg_texture_open,
    NODE_OT_svg_texture_reload,

    PREFERENCES_OT_svg_texture_cache_clear,
)
