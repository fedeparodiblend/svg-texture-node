# SPDX-FileCopyrightText: 2026 Fede Parodi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Requires the extension to be installed, see CONTRIBUTING.md.

blender --background --factory-startup --python-exit-code 1 --python tests/svg_texture_test.py
"""

import contextlib
import gzip
import os
import sys
import tempfile
import unittest

import addon_utils
import bmesh
import bpy

MODULE = "bl_ext.user_default.svg_texture_node"

SVG_WIDE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">
<rect width="100" height="100" fill="#ff0000"/></svg>"""
SVG_TALL = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 200">
<rect width="100" height="200" fill="#0000ff"/></svg>"""


def pdf_create(filepath, colors):
    import pypdfium2
    import pypdfium2.raw as pdfium_c

    document = pypdfium2.PdfDocument.new()
    for r, g, b in colors:
        page = document.new_page(300, 200)
        rect = pdfium_c.FPDFPageObj_CreateNewRect(0, 0, 150, 200)
        pdfium_c.FPDFPageObj_SetFillColor(rect, r, g, b, 255)
        pdfium_c.FPDFPath_SetDrawMode(rect, pdfium_c.FPDF_FILLMODE_WINDING, False)
        pdfium_c.FPDFPage_InsertObject(page, rect)
        page.gen_content()
    document.save(filepath)


def pixel_get(image, u, v):
    width, height = image.size
    offset = (int(v * height) * width + int(u * width)) * 4
    return tuple(round(value, 2) for value in image.pixels[offset:offset + 4])


class SVGTextureTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = os.path.realpath(directory.name)
        bpy.ops.wm.read_homefile(use_factory_startup=True)

    def path(self, *names):
        filepath = os.path.normpath(os.path.join(self.directory, *names))
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        return filepath

    def write(self, name, text):
        filepath = self.path(name)
        with open(filepath, "w", encoding="utf-8") as file:
            file.write(text)
        return filepath

    def node_create(self, filepath, **settings):
        self.material = bpy.data.materials.new("Material")
        self.material.use_fake_user = True
        node = self.material.node_tree.nodes.new("ShaderNodeTexSVG")
        if (resolution := settings.pop("resolution", None)) is not None:
            node.resolution_viewport = node.resolution_render = resolution
        for name, value in settings.items():
            setattr(node, name, value)
        if filepath:
            node.image = bpy.data.images.load(filepath, check_existing=True)
        return node

    def source_get(self, node):
        return os.path.realpath(bpy.path.abspath(node.image.filepath))

    def node_get(self):
        """Find the node again after loading a file."""
        return next(
            node for node in bpy.data.materials["Material.001"].node_tree.nodes
            if node.bl_idname == "ShaderNodeTexSVG"
        )

    def image_node_get(self, node):
        return next(node for node in node.node_tree.nodes if node.type == 'TEX_IMAGE')

    def error_get(self, node):
        return sys.modules[MODULE + ".image_sync"].error_get(node)

    def render_setup(self, node, engine='CYCLES'):
        """Fill the camera with an emissive plane using the node, without linking its vector input."""
        scene = bpy.context.scene
        scene.render.engine = engine
        scene.render.resolution_x = scene.render.resolution_y = 32
        scene.view_settings.view_transform = 'Standard'
        scene.render.dither_intensity = 0.0
        scene.render.image_settings.file_format = 'PNG'
        if engine == 'CYCLES':
            scene.cycles.device = 'CPU'
            scene.cycles.samples = 1
        for ob in [ob for ob in bpy.data.objects if ob.type == 'MESH']:
            bpy.data.objects.remove(ob)
        bpy.ops.mesh.primitive_plane_add(size=2)
        scene.camera.location = (0.0, 0.0, 5.0)
        scene.camera.rotation_euler = (0.0, 0.0, 0.0)
        scene.camera.data.type = 'ORTHO'
        scene.camera.data.ortho_scale = 2.0

        bpy.context.object.data.materials.append(self.material)
        node_tree = node.id_data
        emission = node_tree.nodes.new("ShaderNodeEmission")
        output = next(node for node in node_tree.nodes if node.type == 'OUTPUT_MATERIAL')
        node_tree.links.new(node.outputs["Color"], emission.inputs["Color"])
        node_tree.links.new(emission.outputs[0], output.inputs["Surface"])

    def render(self):
        bpy.context.scene.render.filepath = self.path("render.png")
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(bpy.context.scene.render.filepath, check_existing=False)
        result = pixel_get(image, 0.25, 0.5)
        bpy.data.images.remove(image)
        return result


class RasterizeTest(SVGTextureTestCase):
    def test_svg(self):
        node = self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512')
        self.assertEqual(tuple(node.image_viewport.size), (512, 256))
        self.assertEqual(pixel_get(node.image_viewport, 0.25, 0.5), (1.0, 0.0, 0.0, 1.0))
        self.assertEqual(pixel_get(node.image_viewport, 0.75, 0.5)[3], 0.0)

    def test_svg_tall(self):
        node = self.node_create(self.write("tall.svg", SVG_TALL), resolution='512')
        self.assertEqual(tuple(node.image_viewport.size), (256, 512))

    def test_svgz(self):
        with gzip.open(self.path("wide.svgz"), "wt", encoding="utf-8") as file:
            file.write(SVG_WIDE)
        node = self.node_create(self.path("wide.svgz"), resolution='512')
        self.assertEqual(tuple(node.image_viewport.size), (512, 256))

    def test_pages(self):
        # Illustrator files and templates contain a PDF.
        for name in ("document.pdf", "document.ai", "document.ait"):
            with self.subTest(name=name):
                pdf_create(self.path(name), [(255, 0, 0), (0, 255, 0)])
                node = self.node_create(self.path(name), resolution='CUSTOM', resolution_viewport_custom=333)
                self.assertEqual(node.page_count, 2)
                self.assertEqual(tuple(node.image_viewport.size), (333, 222))
                self.assertEqual(pixel_get(node.image_viewport, 0.25, 0.5), (1.0, 0.0, 0.0, 1.0))
                self.assertEqual(pixel_get(node.image_viewport, 0.75, 0.5)[3], 0.0)
                node.page = 2
                self.assertEqual(pixel_get(node.image_viewport, 0.25, 0.5), (0.0, 1.0, 0.0, 1.0))
                node.page = 9
                self.assertEqual(node.page, 2)

    def test_page_clamped_on_file_change(self):
        filepath = self.path("document.pdf")
        pdf_create(filepath, [(255, 0, 0), (0, 255, 0)])
        node = self.node_create(filepath, resolution='512', page=2)
        node.image = bpy.data.images.load(self.write("wide.svg", SVG_WIDE))
        self.assertEqual((node.page, node.page_count), (1, 1))
        self.assertEqual(tuple(node.image_viewport.size), (512, 256))

    def test_non_ascii_path(self):
        node = self.node_create(self.write("diseño ñandú 图.svg", SVG_WIDE), resolution='512')
        self.assertEqual(tuple(node.image_viewport.size), (512, 256))

    def test_reload(self):
        node = self.node_create(self.write("image.svg", SVG_WIDE), resolution='512')
        self.write("image.svg", SVG_TALL)
        bpy.ops.node.svg_texture_reload()
        self.assertEqual(tuple(node.image_viewport.size), (256, 512))

    def test_errors(self):
        node = self.node_create(self.write("missing.svg", SVG_WIDE))
        os.remove(self.path("missing.svg"))
        bpy.ops.node.svg_texture_reload()
        self.assertEqual(self.error_get(node), "File not found")
        self.assertIn("not a valid SVG", self.error_get(self.node_create(self.write("broken.svg", "broken"))))
        self.assertIn("not a valid PDF", self.error_get(self.node_create(self.write("broken.pdf", "broken"))))
        self.assertIn("PDF compatibility", self.error_get(self.node_create(self.write("legacy.ai", "%!PS"))))
        self.assertIn("Unsupported", self.error_get(self.node_create(self.write("image.eps", "%!PS"))))


class NodeTest(SVGTextureTestCase):
    def test_sockets(self):
        node = self.node_create("")
        self.assertEqual([socket.name for socket in node.inputs], ["Vector"])
        self.assertEqual([socket.name for socket in node.outputs], ["Color", "Alpha"])

    def test_copy_is_independent(self):
        node_a = self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512')
        node_b = self.material.copy().node_tree.nodes[node_a.name]
        self.assertNotEqual(node_a.node_tree, node_b.node_tree)
        self.assertEqual(node_a.image_viewport, node_b.image_viewport)

        node_b.resolution_viewport = '1024'
        self.assertEqual(self.image_node_get(node_a).image.size[0], 512)
        self.assertEqual(node_b.image_viewport.size[0], 1024)
        node_b.resolution_viewport = '512'
        self.assertEqual([image for image in bpy.data.images if image.size[0] == 1024], [])

    def test_colorspace(self):
        filepath = self.write("wide.svg", SVG_WIDE)
        node_a = self.node_create(filepath, resolution='512')
        node_b = self.node_create(filepath, resolution='512')
        self.assertEqual(node_a.colorspace, "sRGB")
        self.assertEqual(node_a.image_viewport, node_b.image_viewport)
        node_b.colorspace = "Non-Color"
        self.assertEqual(node_a.image_viewport.colorspace_settings.name, "sRGB")
        self.assertEqual(node_b.image_viewport.colorspace_settings.name, "Non-Color")

    def test_remove_releases_images(self):
        node = self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512')
        image = node.image_viewport
        node.id_data.nodes.remove(node)
        bpy.data.orphans_purge(do_recursive=True)
        self.assertNotIn(image, list(bpy.data.images))

    def test_clear(self):
        node = self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512')
        node.image = None
        self.assertIsNone(self.image_node_get(node).image)

    def test_image_names(self):
        node_a = self.node_create(self.write("image.svg", SVG_WIDE), resolution='512')
        self.assertEqual(node_a.image_viewport.name, "image-512-raster.png")
        pdf_create(self.path("document.pdf"), [(255, 0, 0), (0, 255, 0)])
        node = self.node_create(self.path("document.pdf"), resolution='512', page=2)
        self.assertEqual(node.image_viewport.name, "document-p2-512-raster.png")

        # The name must stay the same after the file changed, also when it is used more than once.
        node_b = self.node_create(self.path("image.svg"), resolution='512')
        self.write("image.svg", SVG_TALL)
        bpy.ops.node.svg_texture_reload()
        self.assertEqual(node_a.image_viewport, node_b.image_viewport)
        self.assertEqual(node_a.image_viewport.name, "image-512-raster.png")
        node_a.image_viewport.name = "Custom"
        bpy.ops.node.svg_texture_reload()
        self.assertEqual(node_a.image_viewport.name, "Custom")

    def test_shared_vector_file(self):
        pdf_create(self.path("document.pdf"), [(255, 0, 0), (0, 255, 0)])
        node_a = self.node_create(self.path("document.pdf"), resolution='512')
        node_b = self.node_create(self.path("document.pdf"), resolution='512', page=2)
        self.assertEqual(node_a.image, node_b.image)
        self.assertEqual(node_a.image.users, 2)
        self.assertEqual((node_a.page, node_b.page), (1, 2))
        self.assertEqual(node_a.draw_label(), "document.pdf")

    def test_convert(self):
        node = self.node_create(
            self.write("wide.svg", SVG_WIDE), resolution_viewport='512', resolution_render='1024',
        )
        self.image_node_get(node).extension = 'CLIP'
        self.render_setup(node)
        node_tree = node.id_data
        bpy.ops.node.svg_texture_convert(use_all=True)
        self.assertEqual([node for node in node_tree.nodes if node.bl_idname == "ShaderNodeTexSVG"], [])
        image_node = next(node for node in node_tree.nodes if node.type == 'TEX_IMAGE')
        self.assertEqual((image_node.image.size[0], image_node.extension), (1024, 'CLIP'))

        # The result must not need the extension, or any other file.
        bpy.ops.wm.save_as_mainfile(filepath=self.path("file.blend"))
        os.remove(self.path("wide.svg"))
        addon_utils.disable(MODULE)
        try:
            bpy.ops.wm.open_mainfile(filepath=self.path("file.blend"))
            self.assertEqual(self.render(), (1.0, 0.0, 0.0, 1.0))
        finally:
            addon_utils.enable(MODULE, default_set=True)


class ActiveImageTest(SVGTextureTestCase):
    def setUp(self):
        super().setUp()
        self.active_image = sys.modules[MODULE + ".active_image"]

    def reference_find(self, node):
        return sys.modules[MODULE + ".node_utils"].uv_reference_find(node)

    def object_create(self):
        bpy.ops.mesh.primitive_cube_add()
        bpy.context.object.data.materials.append(self.material)

    def uv_aspect_get(self):
        """Width of a projected square, relative to its height."""
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.uv.cube_project(cube_size=2.0, correct_aspect=True)
        bm = bmesh.from_edit_mesh(bpy.context.object.data)
        layer = bm.loops.layers.uv.active
        us, vs = zip(*(loop[layer].uv for loop in next(iter(bm.faces)).loops))
        return round((max(us) - min(us)) / (max(vs) - min(vs)), 2)

    @contextlib.contextmanager
    def shader_editor(self):
        window = bpy.context.window_manager.windows[0]
        area = max(window.screen.areas, key=lambda area: area.width * area.height)
        area.ui_type = 'ShaderNodeTree'
        area.spaces.active.pin = True
        area.spaces.active.node_tree = self.material.node_tree
        region = next(region for region in area.regions if region.type == 'WINDOW')
        with bpy.context.temp_override(window=window, area=area, region=region):
            yield

    def test_uv_reference(self):
        node = self.node_create(self.write("image.svg", SVG_WIDE), resolution='512')
        nodes = node.id_data.nodes
        image_node = nodes.new("ShaderNodeTexImage")
        image_node.image = bpy.data.images.new("Image", 8, 8)
        nodes.active = image_node
        nodes.active = node
        names = set(nodes.keys())
        self.object_create()
        self.active_image.update()
        self.assertEqual(set(nodes.keys()), names)

        bpy.ops.object.mode_set(mode='EDIT')
        self.assertEqual(self.uv_aspect_get(), 1.0)
        self.active_image.update()
        self.assertEqual(self.uv_aspect_get(), 0.5)
        self.assertEqual(nodes.active, node)

        # Follow the settings of the node, and the active texture.
        image = node.image_viewport
        node.image = bpy.data.images.load(self.write("tall.svg", SVG_TALL))
        self.assertNotIn(image, list(bpy.data.images))
        self.active_image.update()
        self.assertEqual(self.uv_aspect_get(), 2.0)
        nodes.active = next(node for node in nodes if node.type == 'OUTPUT_MATERIAL')
        self.active_image.update()
        self.assertEqual(self.uv_aspect_get(), 2.0)
        nodes.active = image_node
        self.active_image.update()
        self.assertEqual(set(nodes.keys()), names)
        self.assertEqual(self.uv_aspect_get(), 1.0)

        # Leaving edit mode must not leave anything behind.
        nodes.active = node
        self.active_image.update()
        self.assertFalse(image_node.show_texture)
        bpy.ops.object.mode_set(mode='OBJECT')
        self.active_image.update()
        self.assertEqual(set(nodes.keys()), names)
        self.assertTrue(image_node.show_texture)
        self.assertEqual(nodes.active, node)

    def test_uv_reference_square(self):
        node = self.node_create(self.write("image.svg", SVG_WIDE.replace("200 100", "100 100")), resolution='512')
        self.object_create()
        bpy.ops.object.mode_set(mode='EDIT')
        self.active_image.update()
        self.assertIsNone(self.reference_find(node))

    def test_uv_reference_storage(self):
        node = self.node_create(self.write("image.svg", SVG_WIDE), resolution='512')
        self.object_create()
        bpy.ops.object.mode_set(mode='EDIT')
        self.active_image.update()
        self.assertIsNotNone(self.reference_find(node))
        filepath = self.path("file.blend")
        bpy.ops.wm.save_as_mainfile(filepath=filepath, copy=True)
        self.active_image.update()
        self.assertIsNotNone(self.reference_find(self.node_get()))

        with bpy.data.libraries.load(filepath) as (_, data_to):
            data_to.materials = ["Material.001"]
        node_tree = data_to.materials[0].node_tree
        self.assertEqual([node for node in node_tree.nodes if node.type == 'TEX_IMAGE'], [])

    def test_uv_reference_duplicate(self):
        node = self.node_create(self.write("image.svg", SVG_WIDE), resolution='512')
        self.object_create()
        bpy.ops.object.mode_set(mode='EDIT')
        self.active_image.update()
        # Undoing can bring back nodes that were already removed.
        material = self.material.copy()
        self.active_image.tag_uv_references()
        self.active_image.update()
        self.assertIsNotNone(self.reference_find(node))
        self.assertEqual([node for node in material.node_tree.nodes if node.type == 'TEX_IMAGE'], [])

    def test_image_editor(self):
        node_a = self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512')
        nodes = node_a.id_data.nodes
        node_b = nodes.new("ShaderNodeTexSVG")
        node_b.image = bpy.data.images.load(self.write("tall.svg", SVG_TALL))
        other = next(node for node in nodes if node.type == 'OUTPUT_MATERIAL')
        nodes.active = other

        with self.shader_editor():
            area = next(area for area in bpy.context.screen.areas if area != bpy.context.area)
            area.ui_type = 'IMAGE_EDITOR'
            space = area.spaces.active

            # Opening a node tree must not change the image.
            nodes.active = node_a
            self.active_image.reset()
            self.active_image.update()
            self.assertIsNone(space.image)

            nodes.active = node_b
            self.active_image.update()
            self.assertEqual(space.image, node_b.image_viewport)

            # Only follow the node when something changed.
            space.image = None
            self.active_image.update()
            self.assertIsNone(space.image)
            node_b.resolution_viewport = '1024'
            self.active_image.update()
            self.assertEqual(space.image, node_b.image_viewport)

            space.use_image_pin = True
            nodes.active = node_a
            self.active_image.update()
            self.assertEqual(space.image, node_b.image_viewport)

    def test_image_editor_vector_file(self):
        """Editors must display the rasterized image when a vector file is chosen."""
        node = self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512')
        area = bpy.context.window_manager.windows[0].screen.areas[0]
        for ui_type in ('IMAGE_EDITOR', 'UV'):
            for use_pin in (False, True):
                with self.subTest(ui_type=ui_type, use_pin=use_pin):
                    area.ui_type = ui_type
                    space = area.spaces.active
                    space.image = node.image
                    space.use_image_pin = use_pin
                    self.active_image.update()
                    self.assertEqual((space.image, space.use_image_pin), (node.image_viewport, use_pin))

    def test_uv_editor_pin(self):
        """Images must only be pinned in edit mode, while a SVG texture node is active."""
        node = self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512')
        nodes = node.id_data.nodes
        image_node = nodes.new("ShaderNodeTexImage")
        image_node.image = bpy.data.images.new("Image", 8, 8)
        output = next(node for node in nodes if node.type == 'OUTPUT_MATERIAL')
        self.object_create()
        nodes.active = image_node

        with self.shader_editor():
            area = next(area for area in bpy.context.screen.areas if area != bpy.context.area)
            area.ui_type = 'UV'
            space = area.spaces.active

            def state_get():
                self.active_image.update()
                return space.image, space.use_image_pin

            state_get()
            nodes.active = node
            self.assertEqual(state_get(), (node.image_viewport, False))
            bpy.ops.object.mode_set(mode='EDIT')
            self.assertEqual(state_get(), (node.image_viewport, True))
            nodes.active = output
            self.assertEqual(state_get(), (node.image_viewport, True))
            nodes.active = image_node
            self.assertFalse(state_get()[1])
            nodes.active = node
            self.assertEqual(state_get(), (node.image_viewport, True))
            # Images that are only used by an editor must not be left behind.
            image = node.image_viewport
            node.image = bpy.data.images.load(self.write("tall.svg", SVG_TALL))
            self.assertNotIn(image, list(bpy.data.images))
            self.assertEqual((space.image, space.use_image_pin), (node.image_viewport, True))
            self.assertEqual(state_get(), (node.image_viewport, True))

            # The pin must not be saved.
            bpy.ops.wm.save_as_mainfile(filepath=self.path("file.blend"))
            self.assertFalse(space.use_image_pin)
            self.assertTrue(state_get()[1])
            bpy.ops.object.mode_set(mode='OBJECT')
            self.assertFalse(state_get()[1])

            # Images pinned by the user are left alone.
            space.image = image_node.image
            space.use_image_pin = True
            bpy.ops.object.mode_set(mode='EDIT')
            self.assertEqual(state_get(), (image_node.image, True))
            bpy.ops.object.mode_set(mode='OBJECT')
            self.assertEqual(state_get(), (image_node.image, True))


class RenderTest(SVGTextureTestCase):
    def test_vector_fallback(self):
        for engine in ('CYCLES', 'BLENDER_EEVEE'):
            with self.subTest(engine=engine):
                bpy.ops.wm.read_homefile(use_factory_startup=True)
                self.render_setup(self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512'), engine)
                self.assertEqual(self.render(), (1.0, 0.0, 0.0, 1.0))

    def test_render_image_used(self):
        node = self.node_create(
            self.write("wide.svg", SVG_WIDE), resolution_viewport='512', resolution_render='1024',
        )
        self.render_setup(node)
        self.render()
        self.assertEqual(self.image_node_get(node).image.size[0], 1024)

    def test_bake(self):
        node = self.node_create(
            self.write("wide.svg", SVG_WIDE), resolution_viewport='512', resolution_render='1024',
        )
        self.render_setup(node)
        nodes = node.id_data.nodes
        image_node = nodes.new("ShaderNodeTexImage")
        image_node.image = bpy.data.images.new("Image", 8, 8)
        nodes.active = image_node
        nodes.active = node
        handlers = sys.modules[MODULE + ".handlers"]
        image_sync = sys.modules[MODULE + ".image_sync"]
        image_sync.use_render_images_set(False)
        image_sync.sync_all_wait()
        self.assertEqual(self.image_node_get(node).image.size[0], 512)
        bpy.ops.object.mode_set(mode='EDIT')
        sys.modules[MODULE + ".active_image"].update()
        self.assertFalse(image_node.show_texture)

        # Blender only calls the handlers when baking from the interface.
        handlers.object_bake_pre(bpy.context.object)
        self.assertEqual(self.image_node_get(node).image.size[0], 1024)
        self.assertTrue(image_node.show_texture)
        self.assertEqual([node for node in nodes if node.type == 'TEX_IMAGE'], [image_node])
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.bake(type='EMIT')
        self.assertEqual(pixel_get(image_node.image, 0.25, 0.5), (1.0, 0.0, 0.0, 1.0))
        handlers.object_bake_end(bpy.context.object)

    def test_background(self):
        """The alpha output must be usable to add a background, including on semi-transparent pixels."""
        filepath = self.write("half.svg", """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
<rect width="50" height="100" fill="#ff0000" fill-opacity="0.5"/></svg>""")
        for engine in ('CYCLES', 'BLENDER_EEVEE'):
            with self.subTest(engine=engine):
                bpy.ops.wm.read_homefile(use_factory_startup=True)
                node = self.node_create(filepath, resolution='512')
                self.render_setup(node, engine)
                node_tree = node.id_data
                mix = node_tree.nodes.new("ShaderNodeMix")
                mix.data_type = 'RGBA'
                inputs = {socket.identifier: socket for socket in mix.inputs}
                inputs["A_Color"].default_value = (1.0, 1.0, 1.0, 1.0)
                node_tree.links.new(node.outputs["Alpha"], inputs["Factor_Float"])
                node_tree.links.new(node.outputs["Color"], inputs["B_Color"])
                emission = next(node for node in node_tree.nodes if node.type == 'EMISSION')
                node_tree.links.new(
                    next(socket for socket in mix.outputs if socket.identifier == "Result_Color"),
                    emission.inputs["Color"],
                )
                r, g, b, _ = self.render()
                # Half of the linear intensity.
                self.assertEqual(r, 1.0)
                self.assertAlmostEqual(g, 0.735, delta=0.01)
                self.assertAlmostEqual(b, 0.735, delta=0.01)


class StorageTest(SVGTextureTestCase):
    """Files must work without the extension, and restore the nodes when it is available."""

    def file_create(self, **settings):
        node = self.node_create(
            self.write("art/wide.svg", SVG_WIDE), resolution_viewport='512', resolution_render='1024', **settings,
        )
        self.render_setup(node)
        node_tree = node.id_data
        frame = node_tree.nodes.new("NodeFrame")
        node.parent = frame
        node.location = (10.0, 20.0)
        node.name = "Logo"
        node.use_custom_color = True
        self.image_node_get(node).interpolation = 'Closest'
        coordinate = node_tree.nodes.new("ShaderNodeTexCoord")
        node_tree.links.new(coordinate.outputs["UV"], node.inputs["Vector"])
        node_tree.nodes.active = node
        bpy.ops.wm.save_as_mainfile(filepath=self.path("file.blend"))

    def node_state_get(self):
        node = bpy.data.materials["Material.001"].node_tree.nodes["Logo"]
        attrs = (
            "bl_idname", "resolution_viewport", "resolution_render", "colorspace", "use_pack",
            "page", "page_count", "digest", "label", "width", "use_custom_color",
        )
        return (
            [getattr(node, attr) for attr in attrs], node.image.name, node.image.filepath,
            tuple(node.location), node.parent.name, node.id_data.nodes.active == node,
            self.image_node_get(node).interpolation,
            sorted((link.from_node.name, link.from_socket.name, link.to_node.name, link.to_socket.name)
                   for link in node.id_data.links),
            sorted(tree.name for tree in bpy.data.node_groups),
            sorted((image.name, image.users) for image in bpy.data.images if image.source == 'FILE'),
        )

    @contextlib.contextmanager
    def extension_disabled(self):
        addon_utils.disable(MODULE)
        try:
            yield
        finally:
            addon_utils.enable(MODULE, default_set=True)

    def test_save_keeps_nodes(self):
        self.file_create()
        state = self.node_state_get()
        self.assertEqual(state[0][0], "ShaderNodeTexSVG")
        for _ in range(3):
            bpy.ops.wm.save_mainfile()
            self.assertEqual(self.node_state_get(), state)
        bpy.ops.wm.open_mainfile(filepath=self.path("file.blend"))
        self.assertEqual(self.node_state_get(), state)

    def test_without_extension(self):
        for use_pack in (True, False):
            with self.subTest(use_pack=use_pack):
                bpy.ops.wm.read_homefile(use_factory_startup=True)
                self.file_create(use_pack=use_pack)
                state = self.node_state_get()
                with self.extension_disabled():
                    bpy.ops.wm.open_mainfile(filepath=self.path("file.blend"))
                    node = bpy.data.materials["Material.001"].node_tree.nodes["Logo"]
                    self.assertEqual((node.bl_idname, node.label), ("ShaderNodeGroup", "wide.svg"))
                    self.assertEqual(self.render(), (1.0, 0.0, 0.0, 1.0))
                    bpy.context.scene.render.filepath = ""
                    # Settings must also be kept when the file is changed without the extension.
                    bpy.ops.wm.save_mainfile()
                    bpy.ops.wm.read_homefile(use_factory_startup=True)
                bpy.ops.wm.open_mainfile(filepath=self.path("file.blend"))
                self.assertEqual(self.node_state_get(), state)

    def test_duplicated_without_extension(self):
        self.file_create()
        with self.extension_disabled():
            bpy.ops.wm.open_mainfile(filepath=self.path("file.blend"))
            bpy.data.materials["Material.001"].copy().use_fake_user = True
            bpy.ops.wm.save_mainfile()
        bpy.ops.wm.open_mainfile(filepath=self.path("file.blend"))
        nodes = [bpy.data.materials[name].node_tree.nodes["Logo"] for name in ("Material.001", "Material.002")]
        self.assertEqual({node.bl_idname for node in nodes}, {"ShaderNodeTexSVG"})
        self.assertNotEqual(nodes[0].node_tree, nodes[1].node_tree)

    def test_toggle_extension(self):
        self.file_create()
        state = self.node_state_get()
        with self.extension_disabled():
            node = bpy.data.materials["Material.001"].node_tree.nodes["Logo"]
            self.assertEqual(node.bl_idname, "ShaderNodeGroup")
        # Timers don't run in background mode.
        sys.modules[MODULE + ".handlers"]._restore_timer()
        self.assertEqual(self.node_state_get(), state)

    def test_append(self):
        self.file_create()
        bpy.ops.wm.read_homefile(use_factory_startup=True)
        bpy.ops.wm.save_as_mainfile(filepath=self.path("other", "directory", "other.blend"))
        bpy.ops.wm.append(directory=self.path("file.blend") + "/Material/", filename="Material.001")
        node = self.node_get()
        self.assertIsNone(self.error_get(node))
        self.assertEqual(self.source_get(node), self.path("art", "wide.svg"))

    def test_link(self):
        self.file_create()
        bpy.ops.wm.read_homefile(use_factory_startup=True)
        bpy.ops.wm.link(directory=self.path("file.blend") + "/Material/", filename="Material.001")
        node = bpy.data.materials["Material.001"].node_tree.nodes["Logo"]
        self.assertEqual(node.bl_idname, "ShaderNodeGroup")
        self.assertEqual(self.image_node_get(node).image.size[0], 1024)


class PreferencesTest(SVGTextureTestCase):
    def test_defaults(self):
        prefs = bpy.context.preferences.addons[MODULE].preferences
        prefs.resolution_viewport = '512'
        prefs.resolution_render = '1024'
        prefs.use_pack = False
        try:
            node = self.node_create("")
            self.assertEqual((node.resolution_viewport, node.resolution_render), ('512', '1024'))
            self.assertFalse(node.use_pack)
        finally:
            for name in ("resolution_viewport", "resolution_render", "use_pack"):
                prefs.property_unset(name)

    def test_cache_clear(self):
        node = self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512', use_pack=False)
        self.node_create(self.write("tall.svg", SVG_TALL), resolution='512')
        bpy.ops.preferences.svg_texture_cache_clear()
        filepath = bpy.path.abspath(node.image_viewport.filepath)
        self.assertEqual(os.listdir(os.path.dirname(filepath)), [os.path.basename(filepath)])


class FileTest(SVGTextureTestCase):
    def test_packed(self):
        node = self.node_create(
            self.write("art/wide.svg", SVG_WIDE), resolution_viewport='512', resolution_render='1024',
        )
        self.render_setup(node)
        bpy.ops.wm.save_as_mainfile(filepath=self.path("a", "file.blend"))
        self.assertEqual(os.listdir(self.path("a")), ["file.blend"])

        # The blend file must be usable on its own.
        os.rename(self.path("a", "file.blend"), self.path("b", "file.blend"))
        os.remove(self.path("art/wide.svg"))
        bpy.ops.wm.open_mainfile(filepath=self.path("b", "file.blend"))
        node = self.node_get()
        self.assertEqual(self.error_get(node), "File not found")
        self.assertEqual((node.image_viewport.size[0], node.image_render.size[0]), (512, 1024))
        self.assertEqual(self.render(), (1.0, 0.0, 0.0, 1.0))

    def test_pack_toggle(self):
        node = self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512')
        bpy.ops.wm.save_as_mainfile(filepath=self.path("file.blend"))
        node = self.node_get()
        self.assertIsNotNone(node.image_viewport.packed_file)
        node.use_pack = False
        self.assertIsNone(node.image_viewport.packed_file)
        self.assertEqual(len(os.listdir(self.path("svg_texture_cache"))), 1)
        node.use_pack = True
        self.assertIsNotNone(node.image_viewport.packed_file)

    def test_source_packed(self):
        """Packed vector files must be usable without the original one, including for other settings."""
        pdf_create(self.path("art/document.pdf"), [(255, 0, 0), (0, 255, 0)])
        node = self.node_create(self.path("art/document.pdf"), resolution='512')
        image = node.image_viewport
        node.image.pack()
        bpy.ops.node.svg_texture_reload()
        self.assertEqual(node.image_viewport, image)
        bpy.ops.wm.save_as_mainfile(filepath=self.path("file.blend"))
        os.remove(self.path("art/document.pdf"))

        bpy.ops.wm.open_mainfile(filepath=self.path("file.blend"))
        node = self.node_get()
        self.assertIsNone(self.error_get(node))
        node.page = 2
        self.assertIsNone(self.error_get(node))
        self.assertEqual(pixel_get(node.image_viewport, 0.25, 0.5), (0.0, 1.0, 0.0, 1.0))

        node.image.unpack(method='WRITE_LOCAL')
        bpy.ops.node.svg_texture_reload()
        self.assertIsNone(self.error_get(node))
        self.assertEqual(self.source_get(node), self.path("textures", "document.pdf"))

    def test_source_packed_reload(self):
        node = self.node_create(self.write("image.svg", SVG_WIDE), resolution='512')
        node.image.pack()
        self.write("image.svg", SVG_TALL)
        bpy.ops.node.svg_texture_reload()
        self.assertEqual(tuple(node.image_viewport.size), (256, 512))
        self.assertIsNotNone(node.image.packed_file)
        os.remove(self.path("image.svg"))
        bpy.ops.node.svg_texture_reload()
        self.assertIsNone(self.error_get(node))
        self.assertEqual(tuple(node.image_viewport.size), (256, 512))

    def test_source_packed_resources(self):
        """Images next to a SVG file must be found while it is packed."""
        image = bpy.data.images.new("Image", 8, 8)
        image.generated_color = (0.0, 1.0, 0.0, 1.0)
        image.filepath_raw = self.path("image.png")
        image.file_format = 'PNG'
        image.save()
        node = self.node_create(self.write("wide.svg", """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">
<image href="image.png" width="10" height="10"/></svg>"""), resolution='512')
        self.assertEqual(pixel_get(node.image_viewport, 0.5, 0.5), (0.0, 1.0, 0.0, 1.0))
        node.image.pack()
        node.resolution_viewport = '1024'
        self.assertEqual(pixel_get(node.image_viewport, 0.5, 0.5), (0.0, 1.0, 0.0, 1.0))

    def test_source_find_missing(self):
        self.node_create(self.write("a/wide.svg", SVG_WIDE), resolution='512')
        bpy.ops.wm.save_as_mainfile(filepath=self.path("file.blend"))
        os.renames(self.path("a", "wide.svg"), self.path("b", "wide.svg"))
        bpy.ops.wm.open_mainfile(filepath=self.path("file.blend"))
        self.assertEqual(self.error_get(self.node_get()), "File not found")
        bpy.ops.file.find_missing_files(directory=self.path("b"))
        bpy.ops.node.svg_texture_reload()
        self.assertIsNone(self.error_get(self.node_get()))
        self.assertEqual(self.source_get(self.node_get()), self.path("b", "wide.svg"))

    def test_paths(self):
        source = self.write("art/wide.svg", SVG_WIDE)
        self.node_create(source, resolution_viewport='512', resolution_render='1024', use_pack=False)

        def image_directory_get(node):
            return os.path.dirname(bpy.path.abspath(node.image_viewport.filepath))

        # The first save makes the paths relative and moves the images next to the blend file.
        bpy.ops.wm.save_as_mainfile(filepath=self.path("a", "file.blend"))
        self.assertEqual(len(os.listdir(self.path("a", "svg_texture_cache"))), 2)
        bpy.ops.wm.open_mainfile(filepath=self.path("a", "file.blend"))
        node = self.node_get()
        self.assertTrue(node.image_viewport.filepath.startswith("//svg_texture_cache"), node.image_viewport.filepath)
        self.assertTrue(node.image.filepath.startswith("//"))
        self.assertEqual(self.source_get(node), source)

        # Saving a copy elsewhere must not change the current file.
        filepath_prev = node.image.filepath
        bpy.ops.wm.save_as_mainfile(filepath=self.path("b", "c", "copy.blend"), copy=True)
        node = self.node_get()
        self.assertEqual(node.image.filepath, filepath_prev)
        self.assertEqual(image_directory_get(node), self.path("a", "svg_texture_cache"))

        bpy.ops.wm.open_mainfile(filepath=self.path("b", "c", "copy.blend"))
        node = self.node_get()
        self.assertIsNone(self.error_get(node))
        self.assertEqual(self.source_get(node), source)
        self.assertEqual(image_directory_get(node), self.path("b", "c", "svg_texture_cache"))

    def test_paths_between_drives(self):
        directory_tests = os.path.dirname(os.path.abspath(__file__))
        if os.path.splitdrive(directory_tests)[0].lower() == os.path.splitdrive(self.directory)[0].lower():
            self.skipTest("Requires the temporary directory to be on another drive")

        # No relative path exists between Windows drives.
        source = self.write("wide.svg", SVG_WIDE)
        with tempfile.TemporaryDirectory(dir=directory_tests) as directory:
            filepath = os.path.join(directory, "file.blend")
            bpy.ops.wm.save_as_mainfile(filepath=filepath)
            self.node_create(source, resolution='512', use_pack=False)
            bpy.ops.wm.save_mainfile()
            bpy.ops.wm.open_mainfile(filepath=filepath)
            node = self.node_get()
            self.assertIsNone(self.error_get(node))
            self.assertEqual(node.image.filepath, source)
            self.assertTrue(node.image_viewport.filepath.startswith("//svg_texture_cache"))
            bpy.ops.wm.read_homefile(use_factory_startup=True)

    def test_source_changed(self):
        """Files must use the latest version of their sources when opened."""
        for use_pack in (True, False):
            with self.subTest(use_pack=use_pack):
                bpy.ops.wm.read_homefile(use_factory_startup=True)
                self.node_create(self.write("image.svg", SVG_WIDE), resolution='512', use_pack=use_pack)
                bpy.ops.wm.save_as_mainfile(filepath=self.path("file.blend"))
                bpy.ops.wm.read_homefile(use_factory_startup=True)
                self.write("image.svg", SVG_TALL)
                bpy.ops.wm.open_mainfile(filepath=self.path("file.blend"))
                node = self.node_get()
                self.assertEqual(tuple(node.image_viewport.size), (256, 512))
                self.assertEqual(tuple(node.image_render.size), (256, 512))

    def test_missing_cache(self):
        self.node_create(self.write("wide.svg", SVG_WIDE), resolution='512', use_pack=False)
        bpy.ops.wm.save_as_mainfile(filepath=self.path("file.blend"))
        for filename in os.listdir(self.path("svg_texture_cache")):
            os.remove(self.path("svg_texture_cache", filename))
        bpy.ops.wm.open_mainfile(filepath=self.path("file.blend"))
        self.assertEqual(pixel_get(self.node_get().image_viewport, 0.25, 0.5), (1.0, 0.0, 0.0, 1.0))


if __name__ == "__main__":
    addon_utils.enable(MODULE, default_set=True)
    result = unittest.main(argv=[__file__], exit=False).result
    if not result.wasSuccessful():
        raise SystemExit(1)
