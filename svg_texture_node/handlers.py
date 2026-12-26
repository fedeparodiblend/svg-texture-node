# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

__all__ = (
    "register",
    "unregister",
)

import os
import time

import bpy
from bpy.app.handlers import persistent

from . import (
    active_image,
    image_sync,
    node_storage,
)
from .node_utils import (
    is_rendering,
    svg_texture_nodes,
)


# -----------------------------------------------------------------------------
# Rendering
#
# These run outside the main thread, except when rendering from a script or in background mode.

@persistent
def render_init(_scene, _depsgraph=None):
    def images_update():
        image_sync.use_render_images_set(True)
        return image_sync.sync_all()

    if bpy.app.background:
        image_sync.use_render_images_set(True)
        image_sync.sync_all_wait()
        return
    while image_sync.main_thread_call(images_update) is False:
        time.sleep(image_sync.TIMER_INTERVAL)


@persistent
def render_end(_scene, _depsgraph=None):
    def images_update():
        image_sync.use_render_images_set(bpy.app.background)
        image_sync.sync_all()

    image_sync.main_thread_call(images_update, wait=False)


# -----------------------------------------------------------------------------
# Baking
#
# Unlike the ones for rendering, these run in the main thread. They are not called when baking from a script.

@persistent
def object_bake_pre(_object, _depsgraph=None):
    # The UV reference must not replace the active image, which is the one Blender bakes to.
    active_image.suspend()
    image_sync.use_render_images_set(True)
    image_sync.sync_all_wait()


@persistent
def object_bake_end(_object, _depsgraph=None):
    image_sync.use_render_images_set(bpy.app.background)
    image_sync.sync_all()


# -----------------------------------------------------------------------------
# Files

@persistent
def load_pre(_filepath):
    # The editors are kept when loading a file without its user interface.
    active_image.suspend()


@persistent
def load_post(_filepath):
    image_sync.reset()
    active_image.reset()
    node_storage.nodes_restore()
    if svg_texture_nodes():
        image_sync.tag_update()


@persistent
def blend_import_post(_import_context):
    if node_storage.nodes_restore():
        image_sync.tag_update()


@persistent
def undo_post(_scene, _depsgraph=None):
    active_image.tag_uv_references()
    image_sync.tag_update()


@persistent
def save_pre(filepath):
    active_image.suspend()

    # Empty for the startup file.
    if not filepath:
        return

    # Store the render images, as they are the ones used when linking from another file.
    directory = os.path.dirname(filepath)
    image_sync.use_render_images_set(True)
    image_sync.sync_all_wait(directory)

    if not is_rendering():
        node_storage.nodes_store()


@persistent
def save_post(filepath):
    if not filepath:
        return

    node_storage.nodes_restore()
    image_sync.use_render_images_set(bpy.app.background or is_rendering())
    image_sync.sync_all()


_handlers = (
    ("blend_import_post", blend_import_post),
    ("load_post", load_post),
    ("load_pre", load_pre),
    ("object_bake_cancel", object_bake_end),
    ("object_bake_complete", object_bake_end),
    ("object_bake_pre", object_bake_pre),
    ("redo_post", undo_post),
    ("render_cancel", render_end),
    ("render_complete", render_end),
    ("render_init", render_init),
    ("save_post", save_post),
    ("save_post_fail", save_post),
    ("save_pre", save_pre),
    ("undo_post", undo_post),
)


@persistent
def depsgraph_update_post(_scene, depsgraph):
    # Reloading the rasterized image, for example from an image editor, updates the node tree that uses it.
    if any(image_sync.is_internal_tree(update.id.original) for update in depsgraph.updates):
        image_sync.tag_update()


def _restore_timer():
    node_storage.nodes_restore()
    image_sync.tag_update()


def register():
    for name, function in _handlers:
        getattr(bpy.app.handlers, name).append(function)
    if not bpy.app.background:
        bpy.app.handlers.depsgraph_update_post.append(depsgraph_update_post)
        # Blender data can't be accessed while registering, but a file may already be open.
        bpy.app.timers.register(_restore_timer, first_interval=0.0)


def unregister():
    if bpy.app.timers.is_registered(_restore_timer):
        bpy.app.timers.unregister(_restore_timer)
    if depsgraph_update_post in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(depsgraph_update_post)
    for name, function in _handlers:
        getattr(bpy.app.handlers, name).remove(function)
