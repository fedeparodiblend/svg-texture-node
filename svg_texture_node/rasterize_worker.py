# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Rasterize one page of a vector document to a PNG file.

This runs as a separate process, to keep Blender responsive and isolated from malformed documents.
The request is read from the standard input and the result written to the standard output, both as JSON.
"""

import json
import os
import struct
import sys
import zlib

# Text Illustrator writes in place of the artwork when "Create PDF Compatible File" is disabled.
AI_NO_PDF_CONTENT = "saved without PDF Content"

PDF_ERROR_PASSWORD = 4


class DocumentError(Exception):
    pass


def png_encode(buffer, width, height, stride, channels):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    color_type = {1: 0, 3: 2, 4: 6}[channels]
    row_size = width * channels
    # Favor speed, these files are a cache.
    compressor = zlib.compressobj(1)
    pixels = bytearray()
    for offset in range(0, height * stride, stride):
        # Each row starts with its filter type.
        pixels += compressor.compress(b"\0")
        pixels += compressor.compress(buffer[offset:offset + row_size])
    pixels += compressor.flush()

    return b"".join((
        b"\x89PNG\r\n\x1a\n",
        chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)),
        chunk(b"IDAT", bytes(pixels)),
        chunk(b"IEND", b""),
    ))


def png_size(data):
    return struct.unpack(">II", data[16:24])


def rasterize_pdf(filepath, page, resolution):
    import pypdfium2

    is_ai = filepath.lower().endswith((".ai", ".ait"))

    with open(filepath, "rb") as file:
        data = file.read()
    try:
        document = pypdfium2.PdfDocument(data)
    except pypdfium2.PdfiumError as ex:
        if getattr(ex, "err_code", None) == PDF_ERROR_PASSWORD:
            raise DocumentError("The file is password protected") from ex
        if is_ai:
            raise DocumentError("The file was saved without PDF compatibility") from ex
        raise DocumentError("The file is not a valid PDF") from ex

    page_count = len(document)
    if page > page_count:
        return None, page_count

    pdf_page = document[page - 1]
    if is_ai and AI_NO_PDF_CONTENT in pdf_page.get_textpage().get_text_bounded():
        raise DocumentError("The file was saved without PDF compatibility")

    # The bitmap size is rounded up, stay below the resolution to not exceed it by one pixel.
    scale = (resolution - 0.001) / max(pdf_page.get_size())
    bitmap = pdf_page.render(
        scale=scale,
        fill_color=(0, 0, 0, 0),
        rev_byteorder=True,
    )
    return (
        png_encode(memoryview(bitmap.buffer).cast("B"), bitmap.width, bitmap.height, bitmap.stride, bitmap.n_channels),
        page_count,
    )


def rasterize_svg(filepath, resources_directory, resolution):
    import resvg_py

    def render(**size):
        try:
            return bytes(resvg_py.svg_to_bytes(
                svg_path=filepath,
                resources_dir=resources_directory,
                **size,
            ))
        except Exception as ex:
            raise DocumentError("The file is not a valid SVG: {:s}".format(str(ex))) from ex

    # The aspect ratio is only known after rendering, use a small image to find the longest side.
    width, height = png_size(render(width=256))
    return render(height=resolution) if height > width else render(width=resolution)


def rasterize(request):
    source = request["source"]
    output = request["output"]
    extension = os.path.splitext(source)[1].lower()

    if extension in {".svg", ".svgz"}:
        data = rasterize_svg(source, request["resources_directory"], request["resolution"])
        page_count = 1
    elif extension in {".pdf", ".ai", ".ait"}:
        data, page_count = rasterize_pdf(source, request["page"], request["resolution"])
    else:
        raise DocumentError("Unsupported file type \"{:s}\"".format(extension))

    if data is not None:
        # Rename once complete, so that a partial file is never loaded.
        output_partial = "{:s}.{:d}.part".format(output, os.getpid())
        try:
            with open(output_partial, "wb") as file:
                file.write(data)
            os.replace(output_partial, output)
        finally:
            if os.path.exists(output_partial):
                os.remove(output_partial)

    return {"page_count": page_count}


def main():
    request = json.load(sys.stdin)
    sys.path[:0] = request["module_paths"]
    try:
        result = rasterize(request)
    except (DocumentError, OSError, MemoryError) as ex:
        result = {"error": str(ex) or type(ex).__name__}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
