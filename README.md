# SVG Texture Node

Use SVG, PDF and PDF-compatible AI files as image textures in Blender's shader editor.

- Drag and drop files into the shader editor, or use *Add > Texture > SVG Texture*.
- Choose the page or artboard, color space, and separate resolutions for the viewport and final renders.
- Transparent backgrounds are kept, and available from the *Alpha* output.
  For a solid background, use the alpha as the factor of a *Mix Color* node.
- No extra render cost. The file is converted to a PNG image before rendering,
  so Cycles and EEVEE use it like any other image texture.
- Rasterized images are packed in the blend file. The vector file can be packed as well.
- Works with the Simplify texture limits and the viewport texture size limit.

Supports `.svg`, `.svgz`, `.pdf`, `.ai` and `.ait` files. Requires Blender 5.2 LTS or newer.

## Usage

All settings are available on the node. The *Node* tab of the sidebar (`N`) has some additional ones:

- *File Path*: The location of the vector file, with a button to pack it in the blend file.
- *Pack Rasterized Image*: Disable to store the rasterized images in a `svg_texture_cache` directory
  next to the blend file instead.
  This keeps the blend file small, and is required to use the Cycles texture cache.
- *Convert to Image Texture*: Replace the selected nodes by regular Image Texture nodes.

In edit mode, a collapsed *UV Reference* node is displayed next to SVG textures that are not square.
Blender ignores nodes from extensions when it looks for the image of a material,
so this is needed for operators like *Unwrap* or *Project from View* to use the aspect ratio of the image.
It is removed when leaving edit mode, and never saved.

### Vector Files

Vector files are managed by Blender like any other image, and can be shared by nodes with different settings.
Use *File > External Data* to pack them, or to find missing ones.

- Press the reload button on the node after editing a vector file. Packed files are updated as well,
  as long as the original file is available.
- Reloading the rasterized image from an image editor has the same effect, unless the vector file is packed.
  The *Auto Reload* extension also works with vector files.
- When a vector file is missing, nodes keep using the last rasterized image.
  Changes to the page or resolution need the vector file.
- Images that are linked from a SVG file are not packed with it, embed them instead.

With the Node Wrangler add-on enabled, `Ctrl T` adds *Texture Coordinate* and *Mapping* nodes
like it does for other textures.

The defaults for new nodes are available from the add-on preferences.
To uninstall, use the menu next to the extension in *Preferences > Get Extensions*.

### Sharing Files

Blend files also work without the extension, for example on another computer or a render farm.
The nodes are saved as regular node groups that contain the rasterized image at its render resolution,
and become SVG texture nodes again when the file is opened with the extension.

Files saved while rendering are an exception, save them again once the render is finished.

### Limitations

- AI and AIT files must be saved with *Create PDF Compatible File* enabled.
- EPS files are not supported, save them as PDF or SVG instead.
- SVG text uses the fonts installed on the system, convert it to outlines for consistent results.
- CMYK colors are converted to sRGB, and may differ from the original application.
- FBX, OBJ and USD files are exported without the texture, like for any image inside of a node group.
  Use *Convert to Image Texture* before exporting.
- glTF files are exported with the viewport resolution.
  To use the render resolution, set both to the same value or use *Convert to Image Texture*.
- SVG textures can't be painted on, or used as the target when baking. Select a regular Image Texture node instead.
  Texture painting changes the regular one that was active before, even when a SVG texture is selected.

## Development

Download the wheels listed in `blender_manifest.toml`, once for each platform
(`macosx_13_0_arm64`, `win_amd64`, `win_arm64`, `manylinux_2_17_x86_64`):

    pip download --no-deps --only-binary=:all: --python-version 3.13 --platform PLATFORM \
        --dest svg_texture_node/wheels pypdfium2==5.16.0 resvg-py==0.5.0

Build, install and test:

    blender --command extension build --source-dir svg_texture_node --output-dir dist
    blender --command extension install-file --repo user_default --enable dist/svg_texture_node-VERSION.zip
    blender --background --factory-startup --python-exit-code 1 --python tests/svg_texture_test.py

## License

GPL-3.0-or-later. Bundles [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) (BSD-3-Clause, Apache-2.0)
and [resvg-py](https://github.com/baseplate-admin/resvg-py) (MIT).
