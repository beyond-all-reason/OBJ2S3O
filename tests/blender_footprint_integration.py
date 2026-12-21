"""Real-model/operator preservation checks. Run with Blender --background --python.

No game launch. Default models cover biped, toes, terminal legs, supporting hand,
TBOT tarsi and multi-foot supports. Outputs use a temporary directory.
"""
import hashlib
import json
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT.parent / 'Beyond-All-Reason-Private'
sys.path[:0] = [str(ROOT), str(GAME / 'tools')]
import blender_glb_ao as addon
import bake_bot_footprints as batch


def snapshot(root):
    result = {}
    for obj in [root, *root.children_recursive]:
        state = {'matrix': [list(row) for row in obj.matrix_world], 'parent': obj.parent.name if obj.parent else None}
        if obj.type == 'MESH':
            state.update(signature=addon.baking.mesh_signature(obj.data),
                uv={layer.name: [list(item.uv) for item in layer.data] for layer in obj.data.uv_layers},
                colors={layer.name: [list(item.color) for item in layer.data] for layer in obj.data.color_attributes},
                normals=[list(item.vector) for item in obj.data.corner_normals],
                materials=[material.name if material else None for material in obj.data.materials])
        result[obj.name] = state
    return result


def run():
    assert bpy.context.scene.glb_footprints.resolution == '512'
    selected = ['armck', 'armwar', 'armack', 'armflea', 'armfido', 'armspid', 'armvang', 'corak']
    rows, _, _ = batch.inventory(GAME, ROOT, selected)
    assert len(rows) == len(selected)
    assert sum(len(row['contacts']) for row in rows) == 14
    start_scene = bpy.context.scene
    before_ids = {name: set(getattr(bpy.data, name)) for name in ('scenes', 'objects', 'meshes', 'materials', 'images')}
    records = []
    with tempfile.TemporaryDirectory(prefix='bar_footprint_test_') as output:
        for row in rows:
            source = Path(row['source'])
            source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
            with batch.common.isolated_scene(bpy) as scene:
                scene.glb_footprints.resolution = '128'
                with bpy.context.temp_override(collection=scene.collection):
                    root = addon.load_glb(bpy.context, str(source))
                scene.glb_tracks.source_albedo = row['material']['albedo']
                scene.glb_tracks.source_normal = row['material']['normal']
                scene.glb_tracks.normal_y = 'OPENGL'
                scene.glb_tracks.normal_packing = 'RG'
                scene.glb_tracks.flip_albedo_y = True
                before = snapshot(root)
                before_images = set(bpy.data.images)
                for contact in row['contacts']:
                    scene.glb_footprints.piece = contact['piece']
                    path = Path(output) / f'f_{source.stem}_{contact["piece"].lower()}_a.png'
                    status = bpy.ops.glb_ao.bake_footprint('EXEC_DEFAULT', filepath=str(path))
                    assert status == {'FINISHED'}, status
                    data = json.loads(path.with_suffix('.json').read_text())
                    assert data['version'] == 4
                    assert data['projection']['image_size'] == [128, 128]
                    assert data['postprocess']['settings']['enabled']
                    assert data['postprocess']['settings']['normal_blend'] == scene.glb_footprints.normal_blend
                    a = addon.track_ui.image_pixels(path)
                    n = addon.track_ui.image_pixels(path.with_name(path.stem[:-2] + '_n.png'))
                    assert np.array_equal(a[:, :, 0], a[:, :, 1]) and np.array_equal(a[:, :, 1], a[:, :, 2])
                    assert not n[:, :, 3].any(), 'Normal PNG alpha must survive saving as zero'
                    assert n[:, :, :3].max() > 0.9, 'PNG normal RGB must survive zero alpha'
                    assert set(data['sources']['meshes']) == set(contact['meshes'])
                    assert set(bpy.data.images) == before_images
                    assert snapshot(root) == before
                    records.append(source.stem + ':' + contact['piece'])
                # The registered UI state must not leak into unrelated GLB exports.
                export = Path(output) / (source.stem + '_test_export.glb')
                assert bpy.ops.glb_ao.export_new('EXEC_DEFAULT', filepath=str(export)) == {'FINISHED'}
                exported = addon.GLB.read(export)
                assert all('glb_footprints' not in scene.get('extras', {}) for scene in exported.document['scenes'])
            assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash
    assert bpy.context.scene is start_scene
    for name, ids in before_ids.items():
        assert set(getattr(bpy.data, name)) == ids, name
    return {'models': len(rows), 'operator_bakes': len(records), 'contacts': records,
            'geometry_uv_normal_color_material_preservation': True,
            'source_bytes_preserved': True, 'temporary_data_cleaned': True,
            'authoring_export_excludes_footprint_ui_state': True}


if __name__ == '__main__':
    addon.register()
    try:
        print(json.dumps(run(), indent=2))
    finally:
        addon.unregister()
