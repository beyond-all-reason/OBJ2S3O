"""Disposable Blender checks for wreck AO, selection scope and remembered paths."""
import math
import os
from pathlib import Path
import sys

import addon_utils
import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.environ.get('BAR_AO_ADDON_DIR', str(Path(__file__).resolve().parents[1])))
import blender_glb_ao as addon

assert os.environ.get('BLENDER_USER_CONFIG'), 'Set BLENDER_USER_CONFIG to a disposable directory before this test'
addon_utils.enable('blender_glb_ao', default_set=True)
assert hasattr(bpy.context.scene, 'glb_wreck')
preferences = bpy.context.preferences.addons['blender_glb_ao'].preferences
expected = dict(workspace='N:/remembered-game/', python_executable='C:/Python313/python.exe',
                manifest_path='N:/remembered-inspection.json', output_folder='N:/remembered-wrecks/')
if '--read-paths' in sys.argv:
    for name, value in expected.items():
        assert getattr(preferences, name).replace('\\', '/') == value, name
        assert getattr(bpy.context.scene.glb_wreck, name).replace('\\', '/') == value, name
    print('PASS: all four wreck paths survive a Blender process restart')
else:
    settings = bpy.context.scene.glb_wreck
    for name, value in expected.items():
        setattr(settings, name, value)
    bpy.ops.wm.save_userpref()
    another = bpy.data.scenes.new('Remembered path test')
    original_scene = bpy.context.window.scene
    bpy.context.window.scene = another
    bpy.context.view_layer.update()
    assert another.glb_wreck.workspace == preferences.workspace
    another.glb_wreck.workspace = 'N:/scene-specific-game/'
    assert another.glb_wreck.workspace == 'N:/scene-specific-game/'
    bpy.context.window.scene = original_scene
    # Keep the saved test preference values for the separate restart check.
    for name, value in expected.items():
        setattr(settings, name, value)
    bpy.ops.wm.save_userpref()
    print('PASS: path preferences, new-scene defaults and saved scene overrides')

    scene = bpy.context.scene
    root = bpy.data.objects.new('Wreck AO root', None)
    scene.collection.objects.link(root)
    root.location = (7, -4, 10)
    root.rotation_euler.z = math.radians(35)
    root.scale = (1.5, .75, 2)
    root['ao_explode'] = True
    mesh = bpy.data.meshes.new('Wreck AO mesh')
    mesh.from_pydata([(-1, 0, -1), (1, 0, 0), (0, 1, 1), (0, -1, .25), (0, 2, .75)],
                     [], [(0, 1, 2), (1, 3, 4)])
    obj = bpy.data.objects.new('Wreck AO target', mesh)
    scene.collection.objects.link(obj)
    obj.parent = root
    obj.shape_key_add(name='Basis')
    key = obj.shape_key_add(name='Frozen damage pose')
    key.data[4].co.z = -.5
    key.value = 1
    settings = scene.glb_ao
    settings.root = root
    settings.unit_type = 'WRECK'
    settings.ground_z = .5
    settings.minimum = .65
    settings.bias = .8
    settings.walk = True
    settings.frame_start, settings.frame_end = 10, 1
    bpy.context.view_layer.update()
    coordinates = [v.co[:] for v in mesh.vertices]
    matrix = obj.matrix_world.copy()
    for domain in ('CORNER', 'POINT'):
        settings.color_attribute = 'AO_'+domain
        layer = mesh.color_attributes.new(name=settings.color_attribute, type='FLOAT_COLOR', domain=domain)
        for item in layer.data:
            item.color = (.4, .3, .2, 1)
        before_rgb = [item.color[:3] for item in layer.data]
        assert bpy.ops.glb_ao.bake_vertex() == {'FINISHED'}
        assert [item.color[:3] for item in layer.data] == before_rgb
        vertex_indices = [l.vertex_index for l in mesh.loops] if domain == 'CORNER' else range(len(mesh.vertices))
        for item, vertex in zip(layer.data, vertex_indices):
            if vertex in (0, 1, 4):
                assert item.color[3] == 0, (domain, vertex, item.color[:])
            else:
                assert item.color[3] >= .65, (domain, vertex, item.color[:])
        material = obj.material_slots[0].material
        output = next(n for n in material.node_tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output)
        assert output.inputs['Surface'].links[0].from_node.type == 'EMISSION', 'Bake must finish in AO Only'
    assert [v.co[:] for v in mesh.vertices] == coordinates
    assert obj.matrix_world == matrix
    assert not any(s.name.startswith('_BAR_AO_BAKE') for s in bpy.data.scenes)
    print('PASS: evaluated below-ground AO is zero despite gain/minimum/bias; root placement, scale, corner/point RGB and AO Only')

    unselected = bpy.data.objects.new('Unselected piece', None)
    scene.collection.objects.link(unselected)
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    assert bpy.ops.glb_ao.mark_explode(enabled=True) == {'FINISHED'}
    assert obj['ao_explode'] is True and not unselected.get('ao_explode', False)
    assert bpy.ops.glb_ao.mark_explode(enabled=False) == {'FINISHED'}
    assert obj['ao_explode'] is False and root['ao_explode'] is True
    print('PASS: explode marking/clearing affects selected objects; ancestor marks remain independent')

print('ALL WRECK AO CHECKS PASSED')
