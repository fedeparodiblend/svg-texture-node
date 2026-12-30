# SVG Texture Node

Adds an **SVG Texture** node to Blender's shader editor. It works like the Image Texture node,
but it opens SVG, PDF and AI files.

## Features

- Drag and drop files into the shader editor, or use *Add > Texture > SVG Texture*.
- Choose the page or artboard of PDF and AI files.
- Set one resolution for the viewport and another for the final render.
- Transparent backgrounds, with an *Alpha* output.
- Reload the file with one click after you edit it.
- No extra render cost, as Cycles and EEVEE use a regular image.
- Blend files also open correctly on computers without this add-on.

## Usage

Download the zip file of the [latest release](https://github.com/fedeparodiblend/svg-texture-node/releases/latest)
and install it in Blender 5.2 LTS or newer.

All the settings are on the node. The [manual](docs/manual.md) has more details.

## Limitations

- AI files must be saved with *Create PDF Compatible File* enabled.
- EPS files are not supported, save them as PDF or SVG instead.
- SVG text uses the fonts installed on the system, convert it to outlines for consistent results.
- CMYK colors are converted to sRGB, and may look different.
- Use *Convert to Image Texture* before you paint on the texture, bake to it, or export to FBX, OBJ or USD.

## License

GPL-3.0-or-later. Bundles [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) (BSD-3-Clause, Apache-2.0)
and [resvg-py](https://github.com/baseplate-admin/resvg-py) (MIT).

This extension is provided "as is", without warranty of any kind. Use it at your own risk.
See the [license](LICENSE) for details.
