"""Bot classification, multi-contact discovery, isolated bounds and channel invariants."""
import json
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / 'Beyond-All-Reason-Private/tools'))
PACKAGE = '_bar_footprint_tests'
package = types.ModuleType(PACKAGE)
package.__path__ = [str(ROOT / 'blender_glb_ao')]
sys.modules[PACKAGE] = package
from importlib import import_module
footprints = import_module(PACKAGE + '.footprints')
tracks = import_module(PACKAGE + '.tracks')
postprocess = import_module(PACKAGE + '.footprint_postprocess')


def patch(x0, x1, y0, y1, z):
    a, b, c, d = (x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)
    return [[a, b, c], [a, c, d]]


def piece(name, *children):
    return {'name': name, 'vertices': 4, 'children': list(children)}


class FootprintTests(unittest.TestCase):
    def test_all_left_contacts_and_toes_belong_to_parent_foot(self):
        tree = [piece('body', piece('foot_F_L', piece('toe_F_L')), piece('foot_F_R'),
                      piece('foot_M_L'), piece('foot_M_R'), piece('foot_B_L'), piece('foot_B_R'))]
        found = footprints.left_contacts(tree)
        self.assertEqual([x['piece'] for x in found], ['foot_B_L', 'foot_F_L', 'foot_M_L'])
        self.assertEqual(found[1]['meshes'], ['foot_F_L', 'toe_F_L'])
        self.assertEqual(found[1]['right_piece'], 'foot_F_R')

    def test_distal_tarsus_and_terminal_leg_fallback(self):
        tree = [piece('body', piece('leg_F_L', piece('tarsus_F_L')), piece('tarsus_F_R'),
                      piece('thigh_B_L', piece('hindleg_L')), piece('hindleg_R'))]
        self.assertEqual([x['piece'] for x in footprints.left_contacts(tree)], ['hindleg_L', 'tarsus_F_L'])

    def test_wheel_bot_has_no_fabricated_foot(self):
        self.assertEqual(footprints.left_contacts([piece('base', piece('wheel'))]), [])

    def test_ambiguous_names_and_unpaired_contacts_fail(self):
        for tree in ([piece('foot_L'), piece('foot_L')], [piece('foot_L')]):
            with self.assertRaises(ValueError):
                footprints.left_contacts(tree)

    def test_half_image_span_square_texels_and_empty_gutters(self):
        projection = footprints.project_footprint(patch(3, 5, -4, 4, 7.5), resolution=128)
        self.assertEqual(projection['ground'], 7.5)
        self.assertEqual(projection['coverage'].shape, (128, 128))
        self.assertEqual(projection['width'], 16)
        self.assertEqual(projection['length'], 16)
        rows, cols = np.nonzero(projection['coverage'])
        self.assertEqual(cols.max() - cols.min() + 1, 64)
        self.assertEqual(rows.max() - rows.min() + 1, 16)
        self.assertEqual(cols.min(), 32)
        self.assertEqual(rows.min(), 56)
        for edge in (projection['coverage'][0], projection['coverage'][-1], projection['coverage'][:, 0], projection['coverage'][:, -1]):
            self.assertFalse(edge.any())

    def test_resolution_changes_pixels_without_changing_physical_bounds(self):
        triangles = patch(3, 5, -4, 4, 7.5)
        default = footprints.project_footprint(triangles, supersampling=1)
        self.assertEqual(default['coverage'].shape, (512, 512))
        for size in (64, 128, 256, 512):
            with self.subTest(size=size):
                projection = footprints.project_footprint(triangles, resolution=size, supersampling=1)
                self.assertEqual(projection['coverage'].shape, (size, size))
                for field in ('bounds', 'ground', 'contact_size', 'image_center', 'width', 'length'):
                    self.assertEqual(projection[field], default[field])
                rows, cols = np.nonzero(projection['coverage'])
                self.assertEqual(cols.max() - cols.min() + 1, size // 2)
                self.assertEqual(rows.max() - rows.min() + 1, size // 8)

    def test_lowest_hit_depth_fade_and_neutral_outside(self):
        triangles = patch(-2, 0, -4, 4, 0) + patch(0, 2, -4, 4, 0.5)
        projection = footprints.project_footprint(triangles, resolution=128)
        count = len(triangles)
        uv = np.full((count, 3, 2), 0.5)
        n = np.tile([0, 0, -1.0], (count, 3, 1))
        t = np.tile([1.0, 0, 0], (count, 3, 1))
        b = np.tile([0, -1.0, 0], (count, 3, 1))
        albedo, normal = tracks.project_material(projection, uv, n, t, b,
            np.array([[[0.8, 0.4, 0.2, 0]]]), np.array([[[0.5, 0.5, 1]]]))
        self.assertEqual(int(normal[56, 64, 3]), 255)
        self.assertEqual(int(normal[72, 64, 3]), 128)
        self.assertEqual(int(albedo[72, 64, 3]), 255)
        np.testing.assert_array_equal(normal[0, 0], [128, 128, 255, 0])
        np.testing.assert_array_equal(albedo[0, 0], [0, 0, 0, 0])
        with tempfile.TemporaryDirectory() as folder:
            albedo, normal, _ = postprocess.process(albedo, normal, [projection['length'], projection['width']], {'enabled': False})
            data, manifest = footprints.save_bundle(Path(folder) / 'f_test_foot_l_a.png', projection, albedo, normal, {})
            self.assertEqual(Path(data['outputs']['normal']['path']).name, 'f_test_foot_l_n.png')
            self.assertEqual(json.loads(manifest.read_text())['projection']['image_size'], [128, 128])

    def test_source_maps_preserve_raw_pixels_and_contact_coverage(self):
        albedo = np.zeros((8, 8, 4), dtype=np.uint8)
        normal = np.zeros_like(albedo)
        albedo[3, 4] = [25, 100, 200, 128]
        normal[3, 4] = [30, 80, 240, 64]
        with tempfile.TemporaryDirectory() as folder:
            source = footprints.save_source_maps(Path(folder) / 'f_test_foot_l_a.png', albedo, normal)
            self.assertEqual({key: Path(item['path']).name for key, item in source.items()}, {
                'albedo': 'source_f_test_foot_l_a.png', 'normal': 'source_f_test_foot_l_n.png',
                'contact': 'source_f_test_foot_l_contact.png'})
            with Image.open(source['albedo']['path']) as image:
                np.testing.assert_array_equal(np.asarray(image), albedo)
            with Image.open(source['normal']['path']) as image:
                np.testing.assert_array_equal(np.asarray(image), normal)
            with Image.open(source['contact']['path']) as image:
                np.testing.assert_array_equal(np.asarray(image), np.repeat(albedo[:, :, 3, None], 3, axis=2))

    def test_batch_verifies_requested_size_and_png_dimensions(self):
        import bake_bot_footprints as batch
        for size in (64, 128, 256, 512):
            with self.subTest(size=size), tempfile.TemporaryDirectory() as folder:
                folder = Path(folder)
                projection = footprints.project_footprint(patch(3, 5, -4, 4, 7.5),
                                                        resolution=size, supersampling=1)
                color = np.zeros((size, size, 4), dtype=np.uint8)
                color[:, :, 3] = np.rint(projection['coverage'] * 255).astype(np.uint8)
                normal = np.empty_like(color)
                normal[:] = (128, 128, 255, 0)
                path = folder / 'f_test_foot_l_a.png'
                sources = footprints.save_source_maps(path, color, normal)
                metadata = {'sources': {'sha256': 'model', 'materials': {}}, 'source_outputs': sources,
                            'settings': {'resolution': size},
                            'postprocess': {'normal_alpha': 'zero; self-illumination disabled'}}
                _, manifest = footprints.save_bundle(path, projection, color, normal, metadata)
                self.assertEqual(batch.verify_bundle(folder, 'model', size), [manifest])
                with self.assertRaisesRegex(ValueError, 'footprint bundle'):
                    batch.verify_bundle(folder, 'model', 128 if size != 128 else 64)
                wrong = folder / 'wrong.png'
                tracks.write_png(wrong, np.zeros((8, 8, 4), dtype=np.uint8))
                for section, key, message in (('outputs', 'albedo', '8-bit RGBA'),
                                               ('source_outputs', 'contact', '8-bit source image')):
                    report = json.loads(manifest.read_text())
                    item = report[section][key]
                    image = Path(item['path'])
                    original = image.read_bytes()
                    image.write_bytes(wrong.read_bytes())
                    item['sha256'] = batch.common.digest(image)
                    manifest.write_text(json.dumps(report))
                    with self.assertRaisesRegex(ValueError, message):
                        batch.verify_bundle(folder, 'model', size)
                    image.write_bytes(original)
                    item['sha256'] = batch.common.digest(image)
                    manifest.write_text(json.dumps(report))

    def test_batch_resolution_default_choices_and_invalid_values(self):
        import bake_bot_footprints as batch
        for args, expected in (([], 512), (['--resolution', '64'], 64), (['--resolution', '128'], 128),
                               (['--resolution', '256'], 256), (['--resolution', '512'], 512)):
            with self.subTest(args=args):
                output = io.StringIO()
                with mock.patch.object(batch, 'inventory', return_value=([], [], [])), contextlib.redirect_stdout(output):
                    self.assertEqual(batch.main(['--dry-run', *args]), 0)
                self.assertEqual(json.loads(output.getvalue())['resolution'], expected)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            batch.main(['--dry-run', '--resolution', '32'])
        self.assertEqual(error.exception.code, 2)

    def test_explicit_bounds_cannot_clip_contact(self):
        with self.assertRaisesRegex(ValueError, 'contain all contact'):
            tracks.project_contact(patch(-2, 2, -4, 4, 0), image_bounds=[[-1, 1], [-4, 4]])

    def test_classification_uses_top_level_movementclass_bot_substring(self):
        sys.path.insert(0, str(ROOT.parent / 'Beyond-All-Reason-Private/tools'))
        import bake_bot_footprints as batch
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            (repo / 'units').mkdir()
            path = repo / 'units/units.lua'
            path.write_text('''return {
                walker = { movementclass = "TBOT3", objectname = "walker.s3o" },
                wheelbot = { movementclass = "ABOTBOMB2", objectname = "wheelbot.s3o" },
                tank = { movementclass = "TANK3", customparams = {movementclass = "BOT3"} },
                absent = { customparams = {movementclass = "BOT3"} },
            }''')
            defs = batch.common.definitions(path)
            names = [name for name, movement, _, _ in defs if movement and 'BOT' in movement]
            self.assertEqual(names, ['walker', 'wheelbot'])

    def test_inventory_resolves_new_glbs_and_retains_wheel_bot_and_missing_models(self):
        sys.path.insert(0, str(ROOT.parent / 'Beyond-All-Reason-Private/tools'))
        import bake_bot_footprints as batch
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            models = repo / 'objects3d/UnitsV2'
            units = repo / 'units'
            registry = repo / 'unitbasedefs/factions_rework'
            for path in (models, units, registry):
                path.mkdir(parents=True)
            for name in ('walker', 'wheelbot', 'tank', 'absent'):
                (models / (name + '.glb')).write_bytes(b'test model identity')
            (units / 'units.lua').write_text('''return {
                walker = {movementclass = "TBOT3", objectname = "walker.s3o"},
                wheelbot = {movementclass = "ABOTBOMB2"},
                tank = {movementclass = "TANK3", customparams = {movementclass = "BOT3"}},
                absent = {customparams = {movementclass = "BOT3"}},
                missing = {movementclass = "BOT3"},
            }''')
            (registry / 'texture_map_definitions.lua').write_text('local textureMaps = {walker="Test", wheelbot="Test"}')
            (registry / 'factions_rework.lua').write_text('local PBR_TEXTURE_SETS = {Test={suite="unittextures/test",normalY="opengl"}}')
            def structure(filename, data):
                contacts = piece('body', piece('foot_F_L'), piece('foot_F_R'), piece('foot_B_L'), piece('foot_B_R'))
                return {'s3ocompat': True, 'pieces': [piece('wheel') if 'wheelbot' in filename else contacts]}
            reader = types.SimpleNamespace(dump_glb=structure)
            with mock.patch.object(batch, 'load_readers', return_value=(reader, footprints.left_contacts)):
                rows, issues, missing = batch.inventory(repo, ROOT, ['*'])
            self.assertFalse(issues)
            self.assertEqual([row['units'][0]['name'] for row in rows], ['walker_rework', 'wheelbot_rework'])
            self.assertEqual([row['status'] for row in rows], ['ready', 'no_contact_geometry'])
            self.assertEqual(len(rows[0]['contacts']), 2)
            self.assertEqual([row['unit'] for row in missing], ['missing'])

    def test_flat_output_overwrite_protects_unrelated_and_modified_files(self):
        import bake_bot_footprints as batch
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'walker.glb'
            source.write_bytes(b'preserved source')
            output = root / 'output'
            output.mkdir()
            stage = root / 'stage'
            stage.mkdir()
            artist = output / 'artist_work.png'
            artist.write_bytes(b'preserve this')
            for name in ('f_walker_foot_l_a.png', 'f_walker_foot_l_n.png', 'source_f_walker_foot_l_contact.png'):
                (stage / name).write_bytes(name.encode())
            data = {'mode': 'footprints', 'sources': {'model': str(source)}, 'outputs': {
                kind: {'path': str(output / name), 'sha256': batch.common.digest(stage / name)}
                for kind, name in (('albedo', 'f_walker_foot_l_a.png'), ('normal', 'f_walker_foot_l_n.png'))}}
            source_name = 'source_f_walker_foot_l_contact.png'
            data['source_outputs'] = {'contact': {'path': str(output / source_name), 'sha256': batch.common.digest(stage / source_name)}}
            (stage / 'f_walker_foot_l_a.json').write_text(json.dumps(data))
            (stage / 'walker_model_structure.json').write_text('{}')
            batch.publish_bundle(output, stage, root / 'backup1', source, 'walker', 'walker_model_structure.json', False)
            self.assertTrue((output / 'f_walker_foot_l_a.png').is_file())
            self.assertEqual(artist.read_bytes(), b'preserve this')
            for pattern in ('f_walker*', 'source_f_walker*'):
                for path in output.glob(pattern):
                    (stage / path.name).write_bytes(path.read_bytes())
            (stage / 'walker_model_structure.json').write_text('{}')
            with self.assertRaisesRegex(FileExistsError, 'Output already exists'):
                batch.publish_bundle(output, stage, root / 'backup2', source, 'walker', 'walker_model_structure.json', False)
            (output / 'f_walker_foot_l_a.png').write_bytes(b'artist edit')
            with self.assertRaisesRegex(FileExistsError, 'missing or modified'):
                batch.publish_bundle(output, stage, root / 'backup3', source, 'walker', 'walker_model_structure.json', True)
            self.assertEqual((output / 'f_walker_foot_l_a.png').read_bytes(), b'artist edit')
            (output / 'f_walker_foot_l_a.png').write_bytes((stage / 'f_walker_foot_l_a.png').read_bytes())
            (output / source_name).write_bytes(b'changed source')
            with self.assertRaisesRegex(FileExistsError, 'missing or modified'):
                batch.publish_bundle(output, stage, root / 'backup_source', source, 'walker', 'walker_model_structure.json', True)
            (output / source_name).write_bytes((stage / source_name).read_bytes())
            batch.publish_bundle(output, stage, root / 'backup4', source, 'walker', 'walker_model_structure.json', True)
            self.assertEqual(artist.read_bytes(), b'preserve this')
            (stage / 'f_walker_foot_l_a.png').write_bytes(b'other model')
            other_source = root / 'other/walker.glb'
            with self.assertRaisesRegex(FileExistsError, 'unrecognized files'):
                batch.publish_bundle(output, stage, root / 'backup5', other_source, 'walker', 'walker_model_structure.json', True)
            self.assertNotEqual((output / 'f_walker_foot_l_a.png').read_bytes(), b'other model')


class PostprocessTests(unittest.TestCase):
    def maps(self):
        color = np.zeros((128, 128, 4), dtype=np.uint8)
        color[44:84, 32:96] = (210, 80, 20, 255)
        normal = np.empty_like(color)
        normal[:] = (128, 128, 255, 0)
        normal[44:84, 32:96] = (180, 95, 235, 220)
        return color, normal

    def test_channels_feather_grayscale_and_no_input_mutation(self):
        color, normal = self.maps()
        original = color.copy(), normal.copy()
        styled, normals, recipe = postprocess.process(color, normal, [20, 20])
        np.testing.assert_array_equal(color, original[0])
        np.testing.assert_array_equal(normal, original[1])
        self.assertFalse(normals[:, :, 3].any())
        np.testing.assert_array_equal(styled[:, :, 0], styled[:, :, 1])
        np.testing.assert_array_equal(styled[:, :, 1], styled[:, :, 2])
        self.assertLessEqual(int(styled[:, :, :3].max()), 75)
        self.assertGreater(int(styled[64, 30, 3]), 0)
        self.assertGreater(int(styled[64, 34, 3]), int(styled[64, 30, 3]))
        self.assertLessEqual(int(styled[:, :, 3].max()), 192)
        self.assertGreater(len(np.unique(styled[:, :, 3])), 20)
        np.testing.assert_array_equal(normals[styled[:, :, 3] == 0],
            np.tile([128, 128, 255, 0], (np.count_nonzero(styled[:, :, 3] == 0), 1)))
        self.assertEqual(recipe['raw_contact_pixel_span'], [64, 40])

    def test_zero_emission_even_with_style_disabled(self):
        color, normal = self.maps()
        styled, normals, _ = postprocess.process(color, normal, [20, 20], {'enabled': False})
        np.testing.assert_array_equal(styled, color)
        np.testing.assert_array_equal(normals[:, :, :3], normal[:, :, :3])
        self.assertFalse(normals[:, :, 3].any())

    def test_imprint_is_negative_and_uses_correct_normal_green_sign(self):
        color, normal = self.maps()
        _, normals, _ = postprocess.process(color, normal, [20, 20],
            {'normal_blend': 1, 'baked_normal_strength': 0, 'grain_strength': 0})
        self.assertGreater(int(normals[64, 33, 0]), 128)
        self.assertLess(int(normals[64, 94, 0]), 128)
        self.assertLess(int(normals[45, 64, 1]), 128)
        self.assertGreater(int(normals[82, 64, 1]), 128)

    def test_normal_mix_endpoints_and_physical_depth_scaling(self):
        color, normal = self.maps()
        _, baked, _ = postprocess.process(color, normal, [20, 20], {'normal_blend': 0})
        _, imprint, _ = postprocess.process(color, normal, [20, 20], {'normal_blend': 1})
        self.assertFalse(np.array_equal(baked, imprint))
        _, scaled, _ = postprocess.process(color, normal, [40, 40], {'normal_blend': 1})
        np.testing.assert_array_equal(imprint, scaled)
        vectors = imprint[:, :, :3].astype(float) * (2 / 255) - 1
        self.assertLess(float(np.max(abs(np.linalg.norm(vectors, axis=-1) - 1))), 0.015)

    def test_reproducible_grain_and_config_validation(self):
        color, normal = self.maps()
        first = postprocess.process(color, normal, [20, 20])
        second = postprocess.process(color, normal, [20, 20])
        np.testing.assert_array_equal(first[0], second[0])
        np.testing.assert_array_equal(first[1], second[1])
        changed = postprocess.process(color, normal, [20, 20], {'seed': 11})
        self.assertFalse(np.array_equal(first[0][:, :, :3], changed[0][:, :, :3]))
        np.testing.assert_array_equal(first[0][:, :, 3], changed[0][:, :, 3])
        np.testing.assert_array_equal(first[1], changed[1])
        for values in ({'bad': 2}, {'feather_px': -1}, {'normal_blend': 1.5}, {'opacity': float('nan')},
                       {'seed': 0.5}, {'enabled': 1}):
            with self.assertRaises(ValueError):
                postprocess.settings(values)

    def test_zero_opacity_and_very_large_feather_have_clear_borders(self):
        color, normal = self.maps()
        empty, normals, _ = postprocess.process(color, normal, [20, 20], {'opacity': 0})
        self.assertFalse(empty[:, :, 3].any())
        self.assertTrue(np.all(normals == [128, 128, 255, 0]))
        soft, _, _ = postprocess.process(color, normal, [20, 20], {'feather_px': 16})
        self.assertFalse(soft[[0, -1], :, 3].any())
        self.assertFalse(soft[:, [0, -1], 3].any())

    def test_bundle_rejects_emissive_normals(self):
        color, normal = self.maps()
        projection = {'coverage': color[:, :, 3] / 255}
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, 'self-illumination'):
                footprints.save_bundle(Path(folder) / 'f_test_foot_l_a.png', projection, color, normal, {})

    def test_batch_json_settings_and_cli_overrides_are_used_in_dry_run(self):
        import bake_bot_footprints as batch
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'settings.json'
            path.write_text(json.dumps({'opacity': 0.4, 'normal_blend': 0.9, 'enabled': True}))
            output = io.StringIO()
            with mock.patch.object(batch, 'inventory', return_value=([], [], [])), contextlib.redirect_stdout(output):
                result = batch.main(['--dry-run', '--postprocess-config', str(path), '--opacity', '0.6', '--no-postprocess'])
            self.assertEqual(result, 0)
            config = json.loads(output.getvalue())['postprocess']
            self.assertEqual(config['opacity'], 0.6)
            self.assertEqual(config['normal_blend'], 0.9)
            self.assertFalse(config['enabled'])


if __name__ == '__main__':
    unittest.main()
