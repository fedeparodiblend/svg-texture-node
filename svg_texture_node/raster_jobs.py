# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Queue of rasterizing processes. Must only be used from the main thread.
"""

__all__ = (
    "RasterSpec",
    "clear",
    "data_digest",
    "error_get",
    "errors_clear",
    "page_count_get",
    "request",
    "source_digest",
    "update",
)

import hashlib
import importlib.util
import json
import os
import subprocess
import sys

from typing import NamedTuple

# Increase when the output changes for the same input, to invalidate existing files.
RASTER_VERSION = 1

# High resolution pages can take hundreds of megabytes each.
PROCESSES_MAX = 4

WORKER_FILEPATH = os.path.join(os.path.dirname(__file__), "rasterize_worker.py")


class RasterSpec(NamedTuple):
    source: str
    # File with the content of the source, this is another one when the source is packed.
    source_data: str
    digest: str
    page: int
    resolution: int

    def filename(self):
        stem = os.path.splitext(os.path.basename(self.source))[0]
        stem = "".join(c if c.isalnum() else "_" for c in stem)[:48]
        return "{:s}-p{:d}-{:d}-{:s}.png".format(stem, self.page, self.resolution, self.digest)


# All keyed by output file-path.
_queue = {}
_running = {}
_errors = {}

# Number of pages by source digest.
_page_counts = {}

# Digests by file-path, along with the file status they are valid for.
_digests = {}


def _hasher_create(data=b""):
    return hashlib.blake2b(data, digest_size=6, salt=bytes((RASTER_VERSION,)))


def _hasher_finish(hasher, filepath):
    # The extension determines how the file is read.
    hasher.update(os.path.splitext(filepath)[1].lower().encode("utf-8"))
    return hasher.hexdigest()


def data_digest(data, filepath):
    """
    Digest of a packed file, the same as for the file it was created from.
    """
    return _hasher_finish(_hasher_create(data), filepath)


def source_digest(filepath):
    status = os.stat(filepath)
    key = (status.st_mtime_ns, status.st_size)
    cached = _digests.get(filepath)
    if cached is not None and cached[0] == key:
        return cached[1]

    with open(filepath, "rb") as file:
        digest = _hasher_finish(hashlib.file_digest(file, _hasher_create), filepath)
    _digests[filepath] = (key, digest)
    return digest


def page_count_get(digest):
    return _page_counts.get(digest)


def error_get(output):
    return _errors.get(output)


def errors_clear():
    _errors.clear()


def request(spec, output):
    if output not in _running:
        _queue[output] = spec


def _module_paths():
    paths = set()
    for name in ("pypdfium2", "resvg_py"):
        module_spec = importlib.util.find_spec(name)
        if module_spec is not None:
            paths.add(os.path.dirname(os.path.dirname(module_spec.origin)))
    return sorted(paths)


def _start(output, spec):
    process = subprocess.Popen(
        (sys.executable, "-I", WORKER_FILEPATH),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    message = {
        "source": spec.source_data,
        "resources_directory": os.path.dirname(spec.source),
        "output": output,
        "page": spec.page,
        "resolution": spec.resolution,
        "module_paths": _module_paths(),
    }
    try:
        process.stdin.write(json.dumps(message).encode("ascii"))
        process.stdin.close()
    except OSError:
        # The process ended early, this is handled along with its exit code.
        pass
    return process


def _finish(output, spec, process):
    with process.stdout:
        lines = process.stdout.read().splitlines()
    try:
        result = json.loads(lines[-1])
    except (IndexError, ValueError):
        result = {"error": "Rasterizing failed with exit code {:d}".format(process.returncode)}

    if (error := result.get("error")) is not None:
        _errors[output] = error
    else:
        _page_counts[spec.digest] = result["page_count"]


def update():
    """
    Start queued processes and handle finished ones, return true when any of them finished.
    """
    finished = [output for output, (_, process) in _running.items() if process.poll() is not None]
    for output in finished:
        spec, process = _running.pop(output)
        _finish(output, spec, process)

    while _queue and len(_running) < PROCESSES_MAX:
        output = next(iter(_queue))
        spec = _queue.pop(output)
        try:
            _running[output] = (spec, _start(output, spec))
        except OSError as ex:
            _errors[output] = "Unable to start rasterizing: {:s}".format(str(ex))
            finished.append(output)

    return bool(finished)


def clear():
    _queue.clear()
    for _, process in _running.values():
        process.kill()
        process.stdout.close()
        process.wait()
    _running.clear()
    _errors.clear()
