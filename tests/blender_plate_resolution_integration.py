"""Exercise plate sizes with Blender: --background --factory-startup --python this file."""
import json
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_glb_ao as addon

addon.register()
scene = bpy.context.scene
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
bpy.ops.mesh.primitive_cube_add(size=8, location=(0, 0, 5))
settings = scene.glb_ao
settings.root = bpy.context.object
assert settings.resolution == 'AUTO'
items = settings.bl_rna.properties['resolution'].enum_items
assert items['64'].value == 0 and items['128'].value == 1
bounds = (Vector((-64, -64, 0)), Vector((64, 64, 10)))
for fx, fz, expected in ((2, 2, 128), (7, 8, 128), (8, 7, 128),
                         (8, 8, 256), (9, 12, 256), (0, 8, 256),
                         (8, 0, 256), (0, 7, 128)):
    settings.footprint_x, settings.footprint_y = fx, fz
    assert addon.baking.plate_resolution(settings, bounds) == expected

with tempfile.TemporaryDirectory(prefix='bar_ao_resolution_') as temp:
    for choice, fx, fz, expected in (('AUTO', 2, 2, 128), ('AUTO', 8, 8, 256),
                                      ('64', 8, 8, 64), ('256', 2, 2, 256)):
        settings.resolution = choice
        settings.footprint_x, settings.footprint_y = fx, fz
        path = Path(temp) / f'{choice}_{fx}_{fz}.png'
        assert bpy.ops.glb_ao.bake_plate(filepath=str(path)) == {'FINISHED'}
        image = bpy.data.images.load(str(path), check_existing=False)
        assert tuple(image.size) == (expected, expected)
        pixels = list(image.pixels[:])
        alpha = pixels[3::4]
        assert max(alpha) > 0
        assert all(alpha[y * expected + x] == 0 for y in range(expected) for x in range(expected)
                   if x in (0, expected - 1) or y in (0, expected - 1))
        bpy.data.images.remove(image)
        metadata = json.loads(path.with_suffix('.json').read_text())
        assert metadata['world_width'] == 2 * max(fx, fz) * 16
        assert metadata['buildinggrounddecalsizex'] == 2 * max(fx, fz)
        assert not any(s.name.startswith('_BAR_AO_BAKE') for s in bpy.data.scenes)
        print(f'PASS: {choice} {fx}x{fz} footprint -> {expected}x{expected} PNG')

    # Verify the saved PNG, not just intermediate arrays, with an asymmetric
    # occluder in both model compatibility modes. Blender reads rows bottom-up.
    cube = settings.root
    root = bpy.data.objects.new('Plate orientation fixture', None)
    scene.collection.objects.link(root)
    cube.parent = root
    cube.location = (12, 8, 4.1)
    settings.root = root
    settings.resolution = '128'
    settings.footprint_x = settings.footprint_y = 2
    settings.distance = 32
    bpy.context.view_layer.update()
    centroids = []
    for compat in (False, True):
        scene['s3ocompat'] = compat
        path = Path(temp) / f'orientation_{compat}.png'
        assert bpy.ops.glb_ao.bake_plate(filepath=str(path)) == {'FINISHED'}
        image = bpy.data.images.load(str(path), check_existing=False)
        alpha = np.array(image.pixels[:]).reshape((128, 128, 4))[:, :, 3]
        y, x = np.indices(alpha.shape)
        centroids.append(((x * alpha).sum() / alpha.sum(), (y * alpha).sum() / alpha.sum()))
        bpy.data.images.remove(image)
    assert centroids[0][0] > 64 and centroids[0][1] < 63, centroids
    assert centroids[1][0] < 63 and centroids[1][1] > 64, centroids
    assert np.allclose(np.array(centroids[0]) + np.array(centroids[1]), [127, 127], atol=0.1), centroids
    print('PASS: saved PNG vertical orientation in both compatibility modes')

addon.unregister()
print('ALL PLATE RESOLUTION CHECKS PASSED')
