# SVG Texture Node manual

## Settings

They are on the node, and the *Node* tab of the sidebar (`N`) has some more:

- *File Path*: The location of the vector file, with a button to pack it in the blend file.
- *Pack Rasterized Image*: Disable to store the rasterized images in a `svg_texture_cache` directory
  next to the blend file. This keeps the blend file small, and is required to use the Cycles texture cache.
- *Convert to Image Texture*: Replace the selected nodes by regular Image Texture nodes.

The add-on preferences have the defaults for new nodes.
For a solid background, use the *Alpha* output as the factor of a *Mix Color* node.

## Vector files

The node opens `.svg`, `.svgz`, `.pdf`, `.ai` and `.ait` files.
Blender manages them like any other image. Use *File > External Data* to pack them, or to find missing ones.

- Press the reload button on the node after editing a file, even if it is packed.
- When a file is missing, nodes keep using the last rasterized image.
- Images that are linked from a SVG file are not packed with it, embed them instead.

## Sharing files

Without the extension, the nodes are regular node groups that contain the rasterized image at its render
resolution. They become SVG texture nodes again when the file is opened with it.
Files saved while rendering are an exception, save them again once the render is finished.

## Other tools

- In edit mode, a temporary *UV Reference* node is shown next to SVG textures that are not square.
  Operators like *Unwrap* need it to use the aspect ratio of the image.
- glTF files are exported with the viewport resolution.
- The Simplify texture limits and the viewport texture size limit also apply to SVG textures.
- `Ctrl T` works like for other textures, with the Node Wrangler add-on enabled.
