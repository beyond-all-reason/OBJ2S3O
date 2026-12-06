"""Bot classification, multi-contact discovery, isolated bounds and channel invariants."""
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = '_bar_footprint_tests'
package = types.ModuleType(PACKAGE)
package.__path__ = [str(ROOT / 'blender_glb_ao')]
sys.modules[PACKAGE] = package
from importlib import import_module
footprints = import_module(PACKAGE + '.footprints')
tracks = import_module(PACKAGE + '.tracks')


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
        projection = footprints.project_footprint(patch(3, 5, -4, 4, 7.5))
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

    def test_lowest_hit_depth_fade_and_neutral_outside(self):
        triangles = patch(-2, 0, -4, 4, 0) + patch(0, 2, -4, 4, 0.5)
        projection = footprints.project_footprint(triangles)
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
            data, manifest = footprints.save_bundle(Path(folder) / 'f_test_foot_l_a.png', projection, albedo, normal, {})
            self.assertEqual(Path(data['outputs']['normal']['path']).name, 'f_test_foot_l_n.png')
            self.assertEqual(json.loads(manifest.read_text())['projection']['image_size'], [128, 128])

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

    def test_overwrite_refuses_unexpected_artist_files_before_using_blender(self):
        import bake_bot_footprints as batch
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'walker.glb'
            source.write_bytes(b'preserved source')
            output = root / 'output'
            destination = output / 'objects3d/UnitsV2/walker'
            destination.mkdir(parents=True)
            data = {'mode': 'footprints', 'sources': {'model': str(source)}, 'outputs': {}}
            (destination / 'f_walker_foot_l_a.json').write_text(json.dumps(data))
            (destination / 'model_structure.json').write_text('{}')
            artist = destination / 'artist_work.png'
            artist.write_bytes(b'preserve this')
            args = types.SimpleNamespace(output_dir=output, overwrite=True)
            row = {'source': str(source), 'relative_model': 'objects3d/UnitsV2/walker.glb'}
            with self.assertRaisesRegex(FileExistsError, 'unexpected or missing files'):
                batch.bake_one(None, None, args, row)
            self.assertEqual(artist.read_bytes(), b'preserve this')


if __name__ == '__main__':
    unittest.main()
