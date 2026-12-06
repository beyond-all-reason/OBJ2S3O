"""Blender 5.2 --background --factory-startup --disable-autoexec --python this_file.

Uses armstump or armacv without modifying it. Optional -- --output <folder> retains a
generated bundle; otherwise use a temporary folder.
"""
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

import bpy
import numpy as np
from mathutils import Matrix

REPO = Path(__file__).resolve().parents[1]
args = argparse.ArgumentParser()
args.add_argument('--output', type=Path)
args.add_argument('--package', type=Path, help='Test the built install ZIP instead of the source package')
args.add_argument('--unit', choices=('armstump', 'armacv'), default='armstump')
args.add_argument('--flip-albedo-y', action='store_true', help='Correct vertically flipped source albedo before projection')
options = args.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
sys.path.insert(0, str(options.package.resolve()) if options.package else str(REPO))
import blender_glb_ao as addon

# Exercise reload/registration, including uninstall/reinstall.
del addon.tracks.project_contact
importlib.reload(addon)
assert callable(addon.tracks.project_contact)
addon.register()
addon.unregister()
addon.register()
for cls in addon.track_ui.CLASSES:
    if issubclass(cls, bpy.types.Operator):
        description = getattr(bpy.ops.glb_ao, cls.bl_idname.split('.')[1]).get_rna_type().description
        assert len(description) > 100
print('PASS: track panel operators register, reload and unregister')

# Source RGB values must bypass Blender display/gamma transforms; private image
# loading must also leave existing images and their color spaces untouched.
with tempfile.TemporaryDirectory(prefix='bar_track_image_input_') as input_folder:
    image_path = Path(input_folder) / 'source.png'
    rgb = np.array([[[20, 128, 240], [230, 64, 10]]], dtype=np.uint8)
    addon.tracks.write_png(image_path, rgb)
    existing = bpy.data.images.load(str(image_path), check_existing=False)
    try:
        images_before = set(bpy.data.images)
        color_space = existing.colorspace_settings.name
        pixels = addon.track_ui.image_pixels(image_path)
        np.testing.assert_allclose(pixels[:, :, :3], rgb / 255, atol=1e-6)
        assert set(bpy.data.images) == images_before
        assert existing.colorspace_settings.name == color_space
    finally:
        bpy.data.images.remove(existing)
print('PASS: raw RGB input sampling preserves texture bytes and existing image state')

game = REPO.parent / 'Beyond-All-Reason-Private'
source = game / f'objects3d/UnitsV2/{options.unit}.glb'
source_bytes = source.read_bytes()
root = addon.load_glb(bpy.context, source)
bpy.context.view_layer.update()
scene = bpy.context.scene
settings = scene.glb_tracks
assert settings.flip_albedo_y is False
settings.flip_albedo_y = options.flip_albedo_y
extras = json.loads(root['bar_ao_extras'])
atlas = Path(extras['tex1']).stem.removesuffix('_Color')
settings.source_albedo = str(game / f'unittextures/novelpbr/{atlas}_Albedo.dds')
settings.source_normal = str(game / f'unittextures/novelpbr/{atlas}_Normal.dds')
settings.normal_packing = 'RG'
assert settings.contact_height == 1
assert settings.padding_percent == 10
scene.frame_set(11, subframe=0.25)
targets = addon.baking.objects_for_model(bpy.context, scene.glb_ao)


def signature():
    return {obj.name: (addon.baking.mesh_signature(obj.data), list(obj.data.materials),
                      [list(row) for row in obj.matrix_world],
                      {layer.name: [tuple(item.uv) for item in layer.data] for layer in obj.data.uv_layers},
                      [tuple(item.vector) for item in obj.data.corner_normals],
                      [list(v.color) for v in obj.data.color_attributes['COLOR_0'].data]) for obj in targets}


before = signature()
selection = list(bpy.context.selected_objects)
active = bpy.context.view_layer.objects.active
triangles, _, basis, sign = addon.track_ui.model_triangles(bpy.context)
assert sign == 1
assert len(triangles) > 100
projected = addon.tracks.project_contact(triangles)
print('CONTACT_MEASUREMENTS', json.dumps({key: projected[key] for key in ('width', 'length', 'bounds', 'sample_height_range')}))
assert projected['width'] > 0 and projected['length'] > 0
assert projected['sample_height_range'][1] < 1
# Central hull is not a contact surface in Stout.
if options.unit == 'armstump':
    assert 25 < projected['width'] < 32
    assert projected['length'] <= 38
    assert projected['coverage'][128].sum() == 0
assert projected['coverage'].sum() > 1000
print(f'PASS: actual {options.unit} below-one-unit contact projection')

# Physical units retain root scale; translation/rotation do not change root-frame bounds.
saved_matrix = root.matrix_world.copy()
root.matrix_world = Matrix.Translation((10, 20, 30)) @ Matrix.Rotation(0.7, 4, 'Z') @ Matrix.Scale(2, 4)
bpy.context.view_layer.update()
scaled_triangles, _, _, _ = addon.track_ui.model_triangles(bpy.context)
scaled = addon.tracks.project_contact(scaled_triangles, contact_height=2)
assert abs(scaled['width'] - projected['width'] * 2) < 1e-4
assert abs(scaled['length'] - projected['length'] * 2) < 1e-4
root.matrix_world = saved_matrix
bpy.context.view_layer.update()
settings.forward_axis = 'NEG_Y'
reversed_triangles, _, _, sign = addon.track_ui.model_triangles(bpy.context)
assert sign == -1
np.testing.assert_allclose(reversed_triangles[:, :, :2], -triangles[:, :, :2])
settings.forward_axis = 'AUTO'
print('PASS: physical root scale, transformed root and explicit forward convention')

temporary = tempfile.TemporaryDirectory(prefix='bar_track_trial_') if options.output is None else None
folder = options.output.resolve() if options.output else Path(temporary.name)
folder.mkdir(parents=True, exist_ok=True)
filepath = folder / f'{options.unit}_tracks_generated.png'
try:
    images_before = set(bpy.data.images)
    assert bpy.ops.glb_ao.bake_track(filepath=str(filepath)) == {'FINISHED'}
    assert source.read_bytes() == source_bytes
    assert signature() == before
    assert list(bpy.context.selected_objects) == selection
    assert bpy.context.view_layer.objects.active == active
    assert scene.frame_current == 11 and scene.frame_subframe == 0.25
    assert bpy.context.scene == scene
    report = json.loads(Path(settings.manifest).read_text())
    assert report['projection']['image_size'][1] == 256
    assert report['settings']['padding_percent'] == 10
    contact_span = report['projection']['bounds']['contact_max'][0] - report['projection']['bounds']['contact_min'][0]
    assert abs(report['tracks']['width'] - contact_span * 1.2) < 1e-8
    assert report['settings']['contact_height'] == 1
    assert report['settings']['flip_albedo_y'] == options.flip_albedo_y
    materials = report['sources']['materials']
    assert materials['references']['tex1'] == extras['tex1']
    assert materials['references']['tex2'] == extras['tex2']
    assert any(atlas + '_Normal.dds' in path for path in materials['normal_candidates'])
    assert Path(materials['selected_normal']['path']).parts[-2:] == ('novelpbr', atlas + '_Normal.dds')
    assert materials['normal_used_for_track'] is True
    assert materials['selected_albedo']['flip_y'] == options.flip_albedo_y
    assert materials['selected_albedo']['sha256'] == hashlib.sha256(Path(settings.source_albedo).read_bytes()).hexdigest()
    assert set(bpy.data.images) == images_before
    assert report['stages']['runtime']['status'] == 'pending'
    if options.unit == 'armstump':
        assert 0.04 < report['projection']['sample_height_range'][0] < 0.05
    image = bpy.data.images.load(str(filepath), check_existing=False)
    image.colorspace_settings.name = 'Non-Color'
    pixels = np.flipud(np.array(image.pixels[:]).reshape(256, -1, 4))
    assert image.size[1] == 256
    assert image.size[0] == round(256 * report['tracks']['repeat_length'] / report['tracks']['width'])
    np.testing.assert_allclose(pixels[:, :, 3], np.rint(projected['coverage'] * 255) / 255, atol=1e-6)
    assert np.max(pixels[:, :, 2]) > 0
    assert len(np.unique(np.rint(pixels[:, :, :3] * 255).reshape(-1, 3), axis=0)) > 20
    assert np.max(pixels[:20, :, 3]) == 0 and np.max(pixels[-20:, :, 3]) == 0
    bpy.data.images.remove(image)
    image = bpy.data.images.load(str(filepath.with_name(filepath.stem + '_normal.png')), check_existing=False)
    image.colorspace_settings.name = 'Non-Color'
    normal_pixels = np.flipud(np.array(image.pixels[:]).reshape(256, -1, 4))
    np.testing.assert_allclose(normal_pixels[:, :, 3], np.rint(projected['depth'] * 255) / 255, atol=1e-6)
    assert np.min(normal_pixels[:, :, 2]) >= 0.498
    assert len(np.unique(np.rint(normal_pixels[:, :, :3] * 255).reshape(-1, 3), axis=0)) > 20
    np.testing.assert_allclose(normal_pixels[projected['coverage'] == 0, :3],
        np.broadcast_to(np.array([128, 128, 255]) / 255, normal_pixels[projected['coverage'] == 0, :3].shape), atol=1e-6)
    bpy.data.images.remove(image)
    class Layout:
        def prop(self, owner, name):
            assert hasattr(owner, name), name
        def label(self, **kwargs):
            pass
        def operator(self, name):
            assert getattr(bpy.ops.glb_ao, name.split('.')[1]).get_rna_type()
        def row(self):
            return self
    addon.track_ui.TRACK_PT_panel.draw(SimpleNamespace(layout=Layout()), bpy.context)
    print('PASS: panel controls bind registered properties/operators after generation')
    assert set(report['outputs']) == {'albedo', 'normal'}
    assert set(report['tracks']['unitdef']) == {'leavetracks', 'tracktype', 'trackwidth', 'trackoffset', 'trackstretch', 'trackstrength'}
    assert {p.name for p in folder.glob(filepath.stem + '*')} == {filepath.name, filepath.stem + '_normal.png', filepath.stem + '.json'}
    print('PASS: operator writes projected albedo/mask + normal/depth PNGs and JSON; preserves source, scene, images, UVs and vertex AO')
    print('PASS: effective PBR albedo and normal atlases are sampled and hashed')
    if options.flip_albedo_y:
        # Compare actual operator outputs with only the albedo control changed.
        # Source UVs, output contact mask and the entire normal/depth PNG must
        # remain identical; a source flip is not a flip of the finished decal.
        saved_ui = settings.manifest, settings.summary
        normal_path = filepath.with_name(filepath.stem + '_normal.png')
        try:
            settings.flip_albedo_y = False
            with tempfile.TemporaryDirectory(prefix='bar_track_albedo_orientation_') as comparison_folder:
                regular_path = Path(comparison_folder) / filepath.name
                assert bpy.ops.glb_ao.bake_track(filepath=str(regular_path)) == {'FINISHED'}
                assert regular_path.read_bytes() != filepath.read_bytes()
                assert regular_path.with_name(regular_path.stem + '_normal.png').read_bytes() == normal_path.read_bytes()
                image = bpy.data.images.load(str(regular_path), check_existing=False)
                try:
                    image.colorspace_settings.name = 'Non-Color'
                    regular_pixels = np.flipud(np.array(image.pixels[:]).reshape(256, -1, 4))
                    np.testing.assert_array_equal(regular_pixels[:, :, 3], pixels[:, :, 3])
                finally:
                    bpy.data.images.remove(image)
        finally:
            settings.flip_albedo_y = True
            settings.manifest, settings.summary = saved_ui
        assert signature() == before
        print('PASS: Flip Albedo Y changes source color sampling only; contact alpha and normal/depth PNG are identical')
    with tempfile.TemporaryDirectory(prefix='bar_track_export_check_') as export_folder:
        exported_path = Path(export_folder) / 'authoring_export.glb'
        assert bpy.ops.glb_ao.export_new(filepath=str(exported_path)) == {'FINISHED'}
        exported = addon.GLB.read(exported_path)
        assert all('glb_tracks' not in item.get('extras', {}) for item in exported.document['scenes'])
        assert all(not key.startswith('bar_track_') for item in exported.document['nodes'] for key in item.get('extras', {}))
    assert source.read_bytes() == source_bytes
    assert signature() == before
    print('PASS: new GLB export excludes track UI state and retains the original source')
    print('TRACK_TRIAL', json.dumps({'outputs': str(folder), 'source_sha256': hashlib.sha256(source_bytes).hexdigest(),
                                   'width': report['tracks']['width'], 'repeat': report['tracks']['repeat_length'],
                                   'stretch': report['tracks']['unitdef']['trackstretch']}))
finally:
    if temporary:
        temporary.cleanup()
