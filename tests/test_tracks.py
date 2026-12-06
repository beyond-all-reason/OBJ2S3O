"""Contact geometry/encoding invariants, runnable without Blender."""
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

import numpy as np

SPEC = importlib.util.spec_from_file_location('bar_tracks', Path(__file__).resolve().parents[1] / 'blender_glb_ao/tracks.py')
tracks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tracks)


def patch(x0, x1, y0, y1, z):
    a, b, c, d = (x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)
    return [[a, b, c], [a, c, d]]


class TrackTests(unittest.TestCase):
    def test_all_low_geometry_included_and_high_geometry_rejected(self):
        triangles = patch(-4, -2, -3, 5, 0.2) + patch(2, 4, -3, 5, 0.8)
        triangles += patch(-8, 8, -10, 10, 1.1)
        projection = tracks.project_contact(triangles, resolution=64, supersampling=1, padding=0)
        self.assertEqual(projection['width'], 8)
        self.assertEqual(projection['length'], 8)
        self.assertEqual(projection['offset'], 1)
        np.testing.assert_array_equal(projection['coverage'][16:48], 0)
        np.testing.assert_array_equal(projection['coverage'][:16], 1)
        np.testing.assert_array_equal(projection['coverage'][48:], 1)

    def test_strict_threshold_and_ground_translation(self):
        for z in (1, 1.001):
            with self.assertRaisesRegex(ValueError, 'No projected contact'):
                tracks.project_contact(patch(-1, 1, -1, 1, z))
        below = tracks.project_contact(patch(-1, 1, -1, 1, -2), padding=0)
        self.assertEqual(below['sample_height_range'], [-2, -2])
        raised = tracks.project_contact(patch(-1, 1, -1, 1, 10.9), ground=10, padding=0)
        self.assertAlmostEqual(raised['sample_height_range'][0], 10.9)

    def test_clip_sloped_triangle_before_measuring(self):
        # Only the half reaching y=1 is below z=1; do not fit the whole y=2 triangle.
        result = tracks.project_contact([[[-1, 0, 0], [1, 0, 0], [0, 2, 2]]], padding=0, resolution=32)
        self.assertAlmostEqual(result['length'], 1)
        self.assertLess(result['sample_height_range'][1], 1)

    def test_lowest_upward_hit_wins(self):
        result = tracks.project_contact(patch(-1, 1, -1, 1, 0.8) + patch(-1, 1, -1, 1, 0.2), padding=0)
        np.testing.assert_allclose(result['height'], 0.2)

    def test_offcenter_contact_retains_ten_percent_gutter_on_each_side(self):
        result = tracks.project_contact(patch(2, 4, -2, 3, 0))
        np.testing.assert_allclose(result['bounds']['right'], [1.8, 4.2])
        self.assertAlmostEqual(result['width'], 2.4)
        self.assertEqual(result['lateral_center'], 3)
        self.assertEqual(result['length'], 5)
        self.assertEqual(result['coverage'].shape, (256, 533))

    def test_asymmetric_orientation_columns_are_travel(self):
        result = tracks.project_contact(patch(-4, -2, -3, 5, 0) + patch(2, 4, 1, 5, 0), padding=0, resolution=64)
        self.assertEqual(result['coverage'][56, 4], 0)
        self.assertEqual(result['coverage'][56, 60], 1)
        self.assertEqual(result['coverage'][4, 4], 1)

    def test_periodic_join_determinism_and_gap(self):
        result = tracks.project_contact(patch(-4, -2, -3, 5, 0) + patch(2, 4, 1, 5, 0), resolution=128, resolution_x=128)
        encoded = tracks.encode_track(result)
        np.testing.assert_array_equal(encoded, tracks.encode_track(result))
        self.assertFalse(np.array_equal(encoded, tracks.encode_track(result, seed=1)))
        np.testing.assert_array_equal(encoded[:, 0], encoded[:, -1])
        np.testing.assert_array_equal(encoded[50:78, :, 1], 0)
        np.testing.assert_array_equal(encoded[:, :, 2], 0)
        # Mip texels sample different neighborhoods and need not be identical.
        # On this asymmetric fixture the seam must not introduce a sharper
        # transition than the actual contact geometry inside the repeat.
        for factor in (1, 2, 4, 8):
            mip = encoded.astype(float).reshape(128 // factor, factor, 128 // factor, factor, 3).mean(axis=(1, 3))
            self.assertLessEqual(np.max(abs(mip[:, 0, 1] - mip[:, -1, 1])),
                                 np.max(abs(np.diff(mip[:, :, 1], axis=1))))

    def test_loader_decode_and_bmp_padding_preserve_data_bytes(self):
        rgb = np.array([[[255, 0, 0], [128, 180, 0], [50, 255, 0]],
                        [[0, 17, 0], [255, 255, 0], [7, 200, 0]]], dtype=np.uint8)
        decoded = tracks.decode_track(rgb)
        np.testing.assert_array_equal(decoded[0, 0], [90, 60, 30, 0])
        np.testing.assert_array_equal(decoded[0, 1], [45, 30, 15, 180])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'track.bmp'
            tracks.write_bmp(path, rgb)
            raw = path.read_bytes()
            self.assertEqual(struct.unpack_from('<iiHH', raw, 18), (3, 2, 1, 24))
            self.assertEqual(raw[54:63], rgb[-1, :, ::-1].tobytes())
            self.assertEqual(raw[66:75], rgb[0, :, ::-1].tobytes())

    def test_bundle_records_physical_settings_and_runtime_pending(self):
        projection = tracks.project_contact(patch(-4, 4, -2, 2, 0), padding=0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample_tracks_generated.png'
            rgba = np.zeros((*projection['coverage'].shape, 4), dtype=np.uint8)
            report, manifest = tracks.save_bundle(path, projection, rgba, rgba, {'settings': {'lifetime': 6}})
            self.assertEqual(report['tracks']['unitdef']['trackstretch'], 0.5)
            self.assertEqual(report['stages']['runtime']['status'], 'pending')
            self.assertEqual(json.loads(manifest.read_text())['outputs']['albedo']['path'], str(path.resolve()))
            self.assertEqual(set(report['outputs']), {'albedo', 'normal'})
            self.assertEqual({p.name for p in Path(folder).iterdir()},
                             {'sample_tracks_generated.png', 'sample_tracks_generated_normal.png', 'sample_tracks_generated.json'})
            self.assertEqual(json.loads(manifest.read_text())['tracks']['unitdef'], report['tracks']['unitdef'])
            for output in report['outputs'].values():
                self.assertTrue(Path(output['path']).is_file())
            for name in ('sample.bmp', 'sample.png', 'Sample_tracks_generated.png', 'sample_tracks_generated_normal.png'):
                with self.assertRaisesRegex(ValueError, 'filename'):
                    tracks.save_bundle(Path(folder) / name, projection, rgba, rgba, {'settings': {'lifetime': 6}})

    def test_depth_alpha_clamps_and_fades_above_ground(self):
        for height, expected in ((-2, 1), (0, 1), (0.25, 0.75), (0.5, 0.5), (0.999, 0.001)):
            projection = tracks.project_contact(patch(-1, 1, -1, 1, height), padding=0)
            np.testing.assert_allclose(projection['depth'], expected)
        translated = tracks.project_contact(patch(-1, 1, -1, 1, 10.5), ground=10, padding=0)
        np.testing.assert_allclose(translated['depth'], 0.5)
        padded = tracks.project_contact(patch(-1, 1, -1, 1, 0.5))
        np.testing.assert_allclose(padded['depth'], padded['coverage'] * 0.5)
        for height, expected in ((0.5, 0.5), (1, 0), (1.5, 0)):
            taller = tracks.project_contact(patch(-1, 1, -1, 1, height), contact_height=2, padding=0)
            np.testing.assert_allclose(taller['depth'], expected)

    def test_uv_transfer_lowest_hit_colors_normal_basis_and_depth(self):
        geometry = patch(-1, 1, -1, 1, 0.2) + patch(-1, 1, -1, 1, 0.8)
        projection = tracks.project_contact(geometry, resolution=16, padding=0)
        # Bottom layer samples red; higher overlapping layer samples green.
        uvs = np.array([[[0.25, 0.5]] * 3] * 2 + [[[0.75, 0.5]] * 3] * 2)
        n = np.tile((0, 0, -1), (4, 3, 1))
        t = np.tile((1, 0, 0), (4, 3, 1))
        b = np.tile((0, -1, 0), (4, 3, 1))
        # Alpha in source tex1 is team color, deliberately zero here.
        albedo = np.array([[[1, 0, 0, 0], [0, 1, 0, 0]]], dtype=float)
        source_normal = np.array([[[0.8, 0.5, 0.9]]])  # tangent (0.6, 0, 0.8)
        rgba, normal = tracks.project_material(projection, uvs, n, t, b, albedo, source_normal)
        np.testing.assert_array_equal(rgba, np.broadcast_to([255, 0, 0, 255], rgba.shape))
        # +right normal maps to decal -green; underside Z becomes upward.
        np.testing.assert_array_equal(normal, np.broadcast_to([128, 51, 230, 204], normal.shape))
        # Mirrored UV bitangent and DirectX green must both be respected.
        source_normal = np.array([[[0.5, 0.8, 0.9]]])
        _, gl = tracks.project_material(projection, uvs, n, t, b, albedo, source_normal)
        _, dx = tracks.project_material(projection, uvs, n, t, b, albedo, source_normal, 'DIRECTX')
        np.testing.assert_array_equal(gl[:, :, 0], 51)
        np.testing.assert_array_equal(dx[:, :, 0], 204)
        _, rg = tracks.project_material(projection, uvs, n, t, b, albedo, source_normal, normal_packing='RG')
        np.testing.assert_allclose(gl, rg, atol=1)  # equivalent vectors at a byte-rounding boundary

    def test_sloped_triangle_uvs_survive_contact_clipping(self):
        projection = tracks.project_contact([[[-1, 0, 0], [1, 0, 0], [0, 2, 2]]], padding=0, resolution=16)
        selected = projection['hit_triangles'] >= 0
        np.testing.assert_array_equal(projection['hit_triangles'][selected], 0)
        # Original vertex 2 remains at y=2, even though clipped bounds end at y=1.
        w2 = projection['barycentric'][selected, 2]
        self.assertTrue(np.all(w2 < 0.5))
        self.assertTrue(np.all(w2 > 0))

    def test_texture_row_orientation_repeat_and_linear_light_filtering(self):
        # Source array is bottom-up, while output rows increase toward right.
        texture = np.array([[[1, 0, 0], [0, 1, 0]], [[0, 0, 1], [1, 1, 1]]], dtype=float)
        sampled = tracks.sample_texture(texture, [[0.25, 0.25], [0.25, 0.75], [1.75, -0.75]])
        np.testing.assert_array_equal(sampled, [[1, 0, 0], [0, 0, 1], [0, 1, 0]])
        projection = tracks.project_contact(patch(-1, 1, -1, 1, 0), padding=0, resolution=8)
        uvs = np.full((2, 3, 2), 0.5)
        n = np.tile((0, 0, 1), (2, 3, 1))
        t = np.tile((1, 0, 0), (2, 3, 1))
        b = np.tile((0, 1, 0), (2, 3, 1))
        albedo = np.array([[[0, 0, 0], [1, 1, 1]]], dtype=float)
        normal_map = np.array([[[0.5, 0.5, 1]]])
        rgba, normal = tracks.project_material(projection, uvs, n, t, b, albedo, normal_map)
        np.testing.assert_array_equal(rgba, np.broadcast_to([188, 188, 188, 255], rgba.shape))
        np.testing.assert_array_equal(normal, np.broadcast_to([128, 128, 255, 255], normal.shape))

    def test_flip_albedo_y_corrects_source_v_without_changing_normals_or_masks(self):
        geometry = patch(-2, -0.5, -1, 1, 0.25) + patch(0.5, 2, 0, 1, 0.75)
        projection = tracks.project_contact(geometry, resolution=16)
        uvs = np.tile((0.5, 0.25), (4, 3, 1))
        original_uvs = uvs.copy()
        n = np.tile((0, 0, -1), (4, 3, 1))
        t = np.tile((1, 0, 0), (4, 3, 1))
        b = np.tile((0, -1, 0), (4, 3, 1))
        # Both maps vary vertically, so flipping the shared UVs would also
        # incorrectly change the normal result. Unit alpha is ignored.
        albedo = np.array([[[1, 0, 0, 0]], [[0, 0, 1, 1]]], dtype=float)
        normal_map = np.array([[[0.8, 0.5, 0.9]], [[0.5, 0.8, 0.9]]])
        regular, regular_normal = tracks.project_material(projection, uvs, n, t, b, albedo, normal_map)
        flipped, flipped_normal = tracks.project_material(projection, uvs, n, t, b, albedo, normal_map,
            flip_albedo_y=True)
        contact = projection['coverage'] > 0
        np.testing.assert_array_equal(regular[contact, :3], np.tile([255, 0, 0], (contact.sum(), 1)))
        np.testing.assert_array_equal(flipped[contact, :3], np.tile([0, 0, 255], (contact.sum(), 1)))
        np.testing.assert_array_equal(flipped[:, :, 3], regular[:, :, 3])
        np.testing.assert_array_equal(flipped_normal, regular_normal)
        np.testing.assert_array_equal(uvs, original_uvs)

    def test_invalid_geometry_and_settings_fail(self):
        for triangles in ([[[0, 0, 0]]], [[[0, 0, 0], [1, 0, 0], [2, 0, 0]]],
                          [[[0, 0, 0], [1, 0, 0], [0, 1, float('nan')]]]):
            with self.assertRaises(ValueError):
                tracks.project_contact(triangles)
        for args in ({'contact_height': 0}, {'padding': -1}, {'resolution': 3}, {'ground': float('inf')}):
            with self.assertRaises(ValueError):
                tracks.project_contact(patch(-1, 1, -1, 1, 0), **args)


if __name__ == '__main__':
    unittest.main()
