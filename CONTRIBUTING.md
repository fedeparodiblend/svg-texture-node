# Contributing

The long-term goal of this extension is code that could be proposed for inclusion in Blender itself,
so every change must be written as if it were the final, published version.

## Code

- Follow the [Blender Python style guide](https://developer.blender.org/docs/handbook/guidelines/python/):
  PEP 8, 120 columns, `'SINGLE_QUOTES'` for enums and `"double quotes"` for other strings.
- Name classes like Blender does: `NODE_OT_*`, `NODE_PT_*`, `NODE_FH_*`.
  List them in a `classes` tuple and register them in order.
- When unsure about naming or structure, copy what `scripts/startup/bl_operators` and `bl_ui` do.
- Start every source file with the SPDX copyright and `GPL-3.0-or-later` headers.
- Write everything in English: code, comments, UI text, documentation and commit messages.
- UI labels use title case. Tooltips are full sentences without a trailing period.
- Do not leave dead code, debug prints, or compatibility code for versions older than Blender 5.2 LTS.

## Comments

- Only explain what the code cannot: a reason, a constraint, or a non-obvious side effect.
- Keep them short, in full sentences ending with a period.
- Describe the code as it is. Never narrate its history ("changed this", "fixed", "now uses").

## Design

- The node is a `ShaderNodeCustomGroup` whose internal node tree contains an Image Texture node.
  Every node owns its internal tree, and nodes with the same settings share their images.
- Vector files are image data-blocks, so Blender manages their path, users and packed file.
  Blender can't read them, so they must never be used by an Image Texture node.
  Never load pixels into them either: saving the image would overwrite the vector file.
- Blend files store the nodes as regular node groups (`node_storage.py`), so they work without the extension.
  Nodes are replaced before saving and restored afterwards, never keep references to them across a save.
- Blender finds the active image of a material in its own nodes only (`active_image.py`).
  Image editors are updated with a timer. In edit mode, UV editors must be pinned to keep the image,
  and UV operators need an additional Image Texture node. Both are temporary, never save them.
- Setting the image of a UV editor from Python also pins it, always restore `use_image_pin`.
- Blender only ever reads PNG files. Rasterizing happens in a separate process (`rasterize_worker.py`),
  which must not import `bpy`.
- Render handlers run outside the main thread when the interface is open.
  Never change Blender data from them directly.
- Handlers for baking run in the main thread, and are not called when baking from a script.
- Without a window, timers don't run and the render images are always used.
- Third-party modules must be GPL-3.0 compatible, and bundled as unmodified wheels from PyPI.
- Follow the [extension platform terms](https://extensions.blender.org/terms-of-service/):
  no updater, no advertising in the UI, no network access, no "Blender" in the name.

## Building

Download the wheels listed in `blender_manifest.toml`, once for each platform
(`macosx_13_0_arm64`, `win_amd64`, `win_arm64`, `manylinux_2_17_x86_64`):

    pip download --no-deps --only-binary=:all: --python-version 3.13 --platform PLATFORM \
        --dest svg_texture_node/wheels pypdfium2==5.16.0 resvg-py==0.5.0

Build and install:

    blender --command extension build --source-dir svg_texture_node --output-dir dist
    blender --command extension install-file --repo user_default --enable dist/svg_texture_node-VERSION.zip

## Testing

Always use `--factory-startup`, so user add-ons are not loaded.

    blender --background --factory-startup --python-exit-code 1 --python tests/svg_texture_test.py

The tests run without a window. Also check changes to timers, editors, edit mode or baking in the interface,
including undo, saving, and materials that contain regular Image Texture nodes.

Never commit third-party artwork, tests must create the files they need.
