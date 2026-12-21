"""Exercise all footprint sizes through the batch exporter in Blender 5.2+.

Run with Blender --background --factory-startup --disable-autoexec --python-exit-code 1
--python tests/blender_footprint_resolution_integration.py from OBJ2S3O.
"""
import copy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

import bpy

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT.parent / 'Beyond-All-Reason-Private'
sys.path[:0] = [str(ROOT), str(GAME / 'tools')]
import blender_glb_ao as addon
import bake_bot_footprints as batch


def run():
    settings = bpy.context.scene.glb_footprints
    assert settings.resolution == '512'
    assert list(settings.bl_rna.properties['resolution'].enum_items.keys()) == ['64', '128', '256', '512']
    rows, _, _ = batch.inventory(GAME, ROOT, ['armwar'])
    assert len(rows) == 1 and rows[0]['status'] == 'ready' and len(rows[0]['contacts']) == 1
    bounds = None
    with tempfile.TemporaryDirectory(prefix='bar_footprint_sizes_') as output:
        for size in (64, 128, 256, 512):
            args = SimpleNamespace(repo=GAME, addon_source=ROOT, output_dir=Path(output) / str(size),
                                   resolution=size, frame=1, contact_height=1.0, flip_albedo_y=True,
                                   postprocess=addon.footprint_postprocess.settings(), overwrite=False)
            row = copy.deepcopy(rows[0])
            batch.bake_one(bpy, addon, args, row)
            manifests = batch.verify_bundle(args.output_dir, batch.common.digest(Path(row['source'])), size)
            assert len(manifests) == 1
            data = json.loads(manifests[0].read_text(encoding='utf-8'))
            assert data['settings']['resolution'] == size
            assert data['projection']['image_size'] == [size, size]
            physical = [data['projection'][key] for key in ('bounds', 'width', 'length', 'image_center')]
            if bounds is None:
                bounds = physical
            else:
                assert physical == bounds
            print(f'PASS: {size}x{size} footprint bundle and unchanged physical bounds')


if __name__ == '__main__':
    addon.register()
    try:
        run()
    finally:
        addon.unregister()
