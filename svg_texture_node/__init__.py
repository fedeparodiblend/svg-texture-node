# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

import bpy

from . import (
    active_image,
    handlers,
    image_sync,
    node_storage,
    nodes,
    operators,
    preferences,
    ui,
)

classes = (
    *preferences.classes,
    *nodes.classes,
    *operators.classes,
    *ui.classes,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    ui.register()
    image_sync.register()
    active_image.register()
    handlers.register()


def unregister():
    handlers.unregister()
    node_storage.nodes_store()
    active_image.unregister()
    image_sync.unregister()
    ui.unregister()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
