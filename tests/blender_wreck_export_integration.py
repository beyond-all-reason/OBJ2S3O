"""Run in background Blender; compare multi-material and generated wreck exports."""
from collections import Counter
from pathlib import Path
import sys
import tempfile

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_glb_ao as addon

addon.register()
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
mesh = bpy.data.meshes.new('two materials')
mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0), (2, 0, 1), (2, 1, 1)],
                 [], [(0, 1, 2), (1, 3, 4)])
mesh.materials.append(bpy.data.materials.new('first'))
mesh.materials.append(bpy.data.materials.new('second'))
mesh.polygons[1].material_index = 1
uv = mesh.uv_layers.new(name='UVMap')
uv2 = mesh.uv_layers.new(name='Second UV')
color = mesh.color_attributes.new(name='COLOR_0', type='FLOAT_COLOR', domain='CORNER')
for i, loop in enumerate(mesh.loops):
    uv.data[i].uv = (i / 10, i / 12)
    uv2.data[i].uv = (i / 15, i / 14)
    color.data[i].color = (i / 10, .25, .75, .5)
obj = bpy.data.objects.new('wreck', mesh)
bpy.context.scene.collection.objects.link(obj)
obj.material_slots[0].link = 'OBJECT'
obj.material_slots[0].material = bpy.data.materials.new('object material')
object_material = obj.material_slots[0].material
bpy.context.scene.glb_ao.root = obj
bpy.context.view_layer.objects.active = obj
obj.select_set(True)


def triangles(glb):
    result = []
    for primitive in glb.document['meshes'][0]['primitives']:
        attrs = {name: glb.accessor(index) for name, index in primitive['attributes'].items()
                 if name in ('POSITION', 'NORMAL', 'TANGENT', 'TEXCOORD_0', 'TEXCOORD_1', 'COLOR_0')}
        assert {'POSITION', 'NORMAL', 'TEXCOORD_0', 'COLOR_0'} <= set(attrs)
        indices = [row[0] for row in glb.accessor(primitive['indices'])]
        for start in range(0, len(indices), 3):
            result.append(tuple(tuple((name, tuple(round(v, 5) for v in attrs[name][index]))
                                      for name in sorted(attrs)) for index in indices[start:start+3]))
    return Counter(result)


with tempfile.TemporaryDirectory() as folder:
    old = str(Path(folder) / 'old.glb')
    fixed = str(Path(folder) / 'fixed.glb')
    assert bpy.ops.glb_ao.export_new(filepath=old) == {'FINISHED'}
    before = addon.GLB.read(old)
    assert len(before.document['meshes'][0]['primitives']) == 2
    obj['bar_wreck_generated'] = True
    assert bpy.ops.glb_ao.export_new(filepath=fixed) == {'FINISHED'}
    after = addon.GLB.read(fixed)
    after.validate_wreck_geometry()
    assert triangles(before) == triangles(after), 'Export changed triangle corners or attributes'
    assert obj.data == mesh and len(mesh.materials) == 2
    assert obj.material_slots[0].link == 'OBJECT' and obj.material_slots[0].material == object_material
    assert [p.material_index for p in mesh.polygons] == [0, 1]
    assert obj['bar_wreck_generated']
    original_validator = addon.GLB.validate_wreck_geometry
    def reject(_self):
        raise ValueError('synthetic validation failure')
    addon.GLB.validate_wreck_geometry = reject
    try:
        try:
            bpy.ops.glb_ao.export_new(filepath=fixed)
        except RuntimeError as error:
            assert 'synthetic validation failure' in str(error)
        else:
            raise AssertionError('Expected validation failure')
    finally:
        addon.GLB.validate_wreck_geometry = original_validator
    assert addon.GLB.read(fixed).digest == after.digest
    assert obj.data == mesh and len(mesh.materials) == 2 and obj['bar_wreck_generated']
    assert obj.material_slots[0].link == 'OBJECT' and obj.material_slots[0].material == object_material
    assert obj.material_slots[0].link == 'OBJECT' and obj.material_slots[0].material == object_material
    assert sorted(p.name for p in Path(folder).iterdir()) == ['fixed.glb', 'old.glb']
print('PASS: one Recoil-safe primitive preserves triangles, UVs, colors and authoring materials')
