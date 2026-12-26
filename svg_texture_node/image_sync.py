# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Keep the images used by SVG texture nodes up to date with their settings.
"""

__all__ = (
    "cache_clear",
    "cache_size_get",
    "error_get",
    "is_internal_tree",
    "is_pending",
    "main_thread_call",
    "path_for_storage",
    "register",
    "reset",
    "sync_all",
    "sync_all_wait",
    "tag_update",
    "unregister",
    "updates_disabled",
    "use_render_images_set",
)

import contextlib
import os
import queue
import shutil
import threading
import time

import bpy

from . import (
    active_image,
    raster_jobs,
)
from .node_utils import (
    image_node_find,
    is_vector_image,
    svg_texture_nodes,
    uv_reference_find,
)

CACHE_DIRNAME = "svg_texture_cache"

# Remove files older than this from the user directory.
CACHE_DAYS_MAX = 30

TIMER_INTERVAL = 0.1

# Size of the thumbnails of vector files on their longest side, and how much smaller their icons are.
PREVIEW_RESOLUTION = 256
PREVIEW_ICON_FACTOR = 8

# Custom property of vector files with the digest their thumbnail was created from.
PREVIEW_KEY = "svg_texture_preview"

# Avoid rasterizing every intermediate value while dragging a slider.
UPDATE_DELAY = 0.25

# Give up when the main thread is blocked, rendering then uses the images that are already loaded.
MAIN_THREAD_TIMEOUT = 30.0


class _State:
    # Use the render instead of the viewport images.
    use_render_images = False
    # Time of the last change that still needs an update.
    tag_time = None
    # Ignore changes to node properties.
    is_locked = False
    # Vector files at the time of the last update, see `_vector_images_state`.
    vector_images = {}
    # The `session_uid` of the internal node trees at the time of the last update.
    tree_uids = frozenset()


# Messages and pending state, by `session_uid` of the internal node tree.
_errors = {}
_pending = set()

_main_thread_queue = queue.SimpleQueue()


# -----------------------------------------------------------------------------
# Files

def _is_same_path(a, b):
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def _directory_ensure(directory):
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError:
        return False
    return os.access(directory, os.W_OK)


def _user_directory():
    return bpy.utils.extension_path_user(__package__, path=CACHE_DIRNAME, create=True)


def _output_directory(node, blend_directory):
    # Packed images only need their file until they are loaded. Others are stored next to the blend file,
    # so that both can be moved together.
    if not node.use_pack and blend_directory:
        directory = os.path.join(blend_directory, CACHE_DIRNAME)
        if _directory_ensure(directory):
            return directory
    return _user_directory()


def _user_directory_clean():
    time_min = time.time() - CACHE_DAYS_MAX * 24 * 60 * 60
    with os.scandir(_user_directory()) as entries:
        for entry in entries:
            try:
                if entry.is_file() and entry.stat().st_mtime < time_min:
                    os.remove(entry.path)
            except OSError:
                pass


def cache_size_get():
    """
    Size in bytes of the files in the user directory.
    """
    with os.scandir(_user_directory()) as entries:
        return sum(entry.stat().st_size for entry in entries if entry.is_file())


def cache_clear():
    """
    Remove the files in the user directory that are not used by the current blend file.
    """
    filepaths_used = {
        os.path.normcase(os.path.normpath(bpy.path.abspath(image.filepath)))
        for image in bpy.data.images if image.packed_file is None
    }
    with os.scandir(_user_directory()) as entries:
        for entry in entries:
            if os.path.normcase(os.path.normpath(entry.path)) in filepaths_used:
                continue
            try:
                if entry.is_file():
                    os.remove(entry.path)
            except OSError:
                pass


def path_for_storage(filepath):
    if not (bpy.data.filepath and bpy.context.preferences.filepaths.use_relative_paths):
        return filepath
    try:
        return bpy.path.relpath(filepath)
    except ValueError:
        # No relative path exists between Windows drives.
        return filepath


# -----------------------------------------------------------------------------
# Vector Files

def _vector_images_state():
    """
    Values that change when Blender or another add-on replaces a vector file.

    Reloading one that is not packed goes unnoticed, as Blender has nothing to update. The Auto Reload extension
    is supported by its own property, with the modification time of the file it reloaded last.
    """
    return {
        image.session_uid: (
            image.filepath,
            image.packed_file.as_pointer() if image.packed_file is not None else None,
            getattr(image, "file_modif_date", None),
        )
        for image in bpy.data.images if is_vector_image(image)
    }


def _source_get(image):
    """
    Return the path of a vector file, the path of a file to read its content from, and the digest of the content.
    """
    source = os.path.normpath(bpy.path.abspath(image.filepath, library=image.library))
    if image.packed_file is None:
        return source, source, raster_jobs.source_digest(source)

    # Rasterizing happens in another process, that can't access packed files.
    data = image.packed_file.data
    digest = raster_jobs.data_digest(data, source)
    source_data = os.path.join(_user_directory(), digest + os.path.splitext(source)[1].lower())
    if not os.path.exists(source_data):
        with open(source_data, "wb") as file:
            file.write(data)
    return source, source_data, digest


def _preview_ensure(image, spec):
    """
    Blender can't create a thumbnail for vector files, use their first page.
    """
    if bpy.app.background or not image.is_editable or image.get(PREVIEW_KEY) == spec.digest:
        return

    spec = spec._replace(page=1, resolution=PREVIEW_RESOLUTION)
    output = os.path.join(_user_directory(), spec.filename())
    if raster_jobs.error_get(output) is not None:
        return
    if not os.path.exists(output):
        raster_jobs.request(spec, output)
        return

    preview = image.preview_ensure()
    image_preview = bpy.data.images.load(output, check_existing=False)
    try:
        width, height = image_preview.size
        preview.image_size = (width, height)
        preview.image_pixels_float = image_preview.pixels[:]
        width, height = (max(size // PREVIEW_ICON_FACTOR, 1) for size in (width, height))
        image_preview.scale(width, height)
        preview.icon_size = (width, height)
        preview.icon_pixels_float = image_preview.pixels[:]
    finally:
        bpy.data.images.remove(image_preview)
    image[PREVIEW_KEY] = spec.digest


# -----------------------------------------------------------------------------
# Images

def _image_filename(image):
    # The name of the file identifies its content, see `RasterSpec.filename`.
    return bpy.path.basename(image.filepath)


def _image_is_valid(image, node, output):
    if image is None or not image.is_editable:
        return False
    if _image_filename(image) != os.path.basename(output):
        return False
    if image.colorspace_settings.name != node.colorspace:
        return False
    if node.use_pack:
        return image.packed_file is not None
    return (
        (image.packed_file is None) and
        _is_same_path(bpy.path.abspath(image.filepath), output) and
        os.path.exists(output)
    )


def _output_ensure(image, node, spec, output):
    """
    Return true when the output is available, otherwise request it.
    """
    if _image_is_valid(image, node, output) or os.path.exists(output):
        return True

    # Avoid rasterizing when only the location changes, this also works when the source file is missing.
    if image is not None and _image_filename(image) == os.path.basename(output):
        try:
            if image.packed_file is not None:
                with open(output, "wb") as file:
                    file.write(image.packed_file.data)
            else:
                shutil.copyfile(bpy.path.abspath(image.filepath), output)
            return True
        except OSError:
            pass

    raster_jobs.request(spec, output)
    return False


def _image_ensure(image, node, output):
    # Nodes with the same settings share their images.
    for image_iter in (image, *bpy.data.images):
        if _image_is_valid(image_iter, node, output):
            if image_iter.size[0] == 0:
                image_iter.reload()
            return image_iter

    image = bpy.data.images.load(output, check_existing=False)
    image.colorspace_settings.name = node.colorspace
    if node.use_pack:
        image.pack()
        # Don't refer to the user directory, this is also where the image is unpacked to.
        image.filepath_raw = "//" + os.path.basename(output)
    else:
        image.filepath = path_for_storage(output)
    return image


def _image_rename(image, node, resolution):
    """
    Use a readable name, unless the image was renamed by the user.
    """
    stem = os.path.splitext(bpy.path.basename(node.image.filepath))[0]
    page = "-p{:d}".format(node.page) if node.page_count > 1 else ""
    name = "{:s}{:s}-{:d}-raster.png".format(stem, page, resolution)
    # The name is not available while the previous version of the image is still in use.
    if image.name != name and image.name.startswith((name, _image_filename(image))) and name not in bpy.data.images:
        image.name = name


def _image_is_unused(image):
    if image.users == 0:
        return True
    # Editors are users as well, but they can display another image.
    users = bpy.data.user_map(subset={image})[image]
    return not image.use_fake_user and all(user.id_type in {'SCREEN', 'WINDOWMANAGER'} for user in users)


def _node_images_set(node, image_viewport, image_render):
    images_prev = {node.image_viewport, node.image_render} - {None}
    node.image_viewport = image_viewport
    node.image_render = image_render

    image_node = image_node_find(node.node_tree)
    if image_node is not None:
        image = image_render if _State.use_render_images else image_viewport
        if image_node.image != image:
            image_node.image = image

    reference = uv_reference_find(node)
    if reference is not None and reference.image != image_viewport:
        reference.image = image_viewport

    for image in images_prev - {image_viewport, image_render}:
        if _image_is_unused(image):
            active_image.image_replace(image, image_viewport)
            bpy.data.images.remove(image)


def _node_sync(node, blend_directory, sources):
    """
    Return true when the images match the settings, false when they are still being rasterized.
    """
    if node.image is None:
        _node_images_set(node, None, None)
        return True

    uid = node.image.session_uid
    try:
        if uid not in sources:
            sources[uid] = _source_get(node.image)
    except FileNotFoundError:
        # Swap the images regardless, so files can be used without their source.
        if node.image_viewport is not None and node.image_render is not None:
            _node_images_set(node, node.image_viewport, node.image_render)
        raise

    source, source_data, digest = sources[uid]
    spec = raster_jobs.RasterSpec(
        source=source,
        source_data=source_data,
        digest=digest,
        page=node.page,
        resolution=node.resolution_viewport_get(),
    )
    spec_render = spec._replace(resolution=node.resolution_render_get())

    directory = _output_directory(node, blend_directory)
    output = os.path.join(directory, spec.filename())
    output_render = os.path.join(directory, spec_render.filename())

    for path in (output, output_render):
        if (error := raster_jobs.error_get(path)) is not None:
            raise RuntimeError(error)

    if node.digest != digest:
        page_count = raster_jobs.page_count_get(digest)
        if page_count is None:
            # The file changed, its number of pages is only known after rasterizing.
            raster_jobs.request(spec, output)
            return False
        node.page_count = page_count
        node.digest = digest
        if node.page > page_count:
            node.page = page_count
            return _node_sync(node, blend_directory, sources)

    # Evaluate both, so that they are rasterized in parallel.
    is_ready = _output_ensure(node.image_viewport, node, spec, output)
    is_ready_render = _output_ensure(node.image_render, node, spec_render, output_render)
    if not (is_ready and is_ready_render):
        return False

    image_viewport = _image_ensure(node.image_viewport, node, output)
    image_render = _image_ensure(node.image_render, node, output_render)
    _node_images_set(node, image_viewport, image_render)
    _image_rename(image_viewport, node, spec.resolution)
    _image_rename(image_render, node, spec_render.resolution)
    _preview_ensure(node.image, spec)
    return True


@contextlib.contextmanager
def updates_disabled():
    """
    Change node properties without tagging them for an update.
    """
    is_locked_prev = _State.is_locked
    _State.is_locked = True
    try:
        yield
    finally:
        _State.is_locked = is_locked_prev


def sync_all(blend_directory=None):
    """
    Return true when there is nothing left to rasterize.
    """
    if blend_directory is None:
        blend_directory = os.path.dirname(bpy.data.filepath)

    _errors.clear()
    _pending.clear()
    _State.tag_time = None
    # Nodes can share their vector file.
    sources = {}
    nodes = svg_texture_nodes()
    with updates_disabled():
        for node in nodes:
            if node.node_tree is None:
                continue
            uid = node.node_tree.session_uid
            try:
                if not _node_sync(node, blend_directory, sources):
                    _pending.add(uid)
            except FileNotFoundError:
                _errors[uid] = "File not found"
            except (OSError, RuntimeError) as ex:
                _errors[uid] = str(ex)
    _State.vector_images = _vector_images_state()
    _State.tree_uids = frozenset(node.node_tree.session_uid for node in nodes if node.node_tree is not None)
    return not _pending


def sync_all_wait(blend_directory=None):
    while not sync_all(blend_directory):
        while not raster_jobs.update():
            time.sleep(0.01)


def use_render_images_set(value):
    _State.use_render_images = value


def tag_update():
    if _State.is_locked:
        return
    if bpy.app.background:
        # Timers don't run without a window.
        sync_all_wait()
    else:
        _State.tag_time = time.monotonic()


def is_internal_tree(id_data):
    return id_data.session_uid in _State.tree_uids


def error_get(node):
    return _errors.get(node.node_tree.session_uid)


def is_pending(node):
    return _State.tag_time is not None or node.node_tree.session_uid in _pending


def reset():
    raster_jobs.clear()
    _errors.clear()
    _pending.clear()
    _State.tag_time = None
    _State.use_render_images = bpy.app.background


# -----------------------------------------------------------------------------
# Main Thread

def main_thread_call(function, *, wait=True):
    """
    Run a function in the main thread and return its result, or None if it didn't run in time.
    """
    if threading.current_thread() is threading.main_thread():
        return function()

    result = []
    done = threading.Event()

    def run():
        try:
            result.append(function())
        finally:
            done.set()

    _main_thread_queue.put(run)
    if wait:
        done.wait(MAIN_THREAD_TIMEOUT)
    return result[0] if result else None


def _redraw_node_editors():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'NODE_EDITOR':
                area.tag_redraw()


def _timer():
    while not _main_thread_queue.empty():
        _main_thread_queue.get()()

    # These can change outside of the node, for example when packing or looking for missing files.
    if _State.tag_time is None and _vector_images_state() != _State.vector_images:
        tag_update()

    is_tagged = _State.tag_time is not None and time.monotonic() - _State.tag_time > UPDATE_DELAY
    if raster_jobs.update() or is_tagged:
        sync_all()
        _redraw_node_editors()
    return TIMER_INTERVAL


def register():
    reset()
    _user_directory_clean()
    if not bpy.app.background:
        bpy.app.timers.register(_timer, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_timer):
        bpy.app.timers.unregister(_timer)
    raster_jobs.clear()
