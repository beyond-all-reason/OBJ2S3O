"""Run with Blender 5.2 --background --factory-startup --python <this file>."""
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

REPO = Path(__file__).resolve().parents[1]
REFERENCE_GLB = Path(os.environ.get('BAR_AO_REFERENCE_GLB', REPO / 'armanac.glb'))
sys.path.insert(0, str(REPO))
import blender_glb_ao as addon

# Reproduce an update with an older helper module still cached in Blender.
del addon.baking.current_plate_dimensions
importlib.reload(addon)
assert callable(addon.baking.current_plate_dimensions)
assert addon.GLB is addon.glb.GLB
print('PASS: add-on reload refreshes cached helper modules')

from blender_glb_ao import baking
from blender_glb_ao.glb import GLB


def assert_clean(scene):
    assert bpy.context.scene == scene
    assert not any(s.name.startswith('_BAR_AO_BAKE') for s in bpy.data.scenes)
    assert not any(m.name.startswith('_BAR_AO_MATERIAL') for m in bpy.data.materials)


def assert_geometry_preserved(before, after):
    # Color streams may be replaced in place or compacted by the preserving writer.
    for mi, pi, _, _ in before.primitives():
        old = before.document['meshes'][mi]['primitives'][pi]
        new = after.document['meshes'][mi]['primitives'][pi]
        for name, accessor in old['attributes'].items():
            if name != 'COLOR_0':
                assert before.accessor(accessor) == after.accessor(new['attributes'][name]), name
        if 'indices' in old:
            assert before.accessor(old['indices']) == after.accessor(new['indices'])


def source_bounds(source):
    document = source.document
    points = []

    def walk(index, parent):
        node = document['nodes'][index]
        if 'matrix' in node:
            local = Matrix([node['matrix'][i:i + 4] for i in range(0, 16, 4)]).transposed()
        else:
            x, y, z, w = node.get('rotation', [0, 0, 0, 1])
            local = Matrix.LocRotScale(Vector(node.get('translation', [0, 0, 0])),
                                      Quaternion((w, x, y, z)), Vector(node.get('scale', [1, 1, 1])))
        world = parent @ local
        if 'mesh' in node:
            for p in document['meshes'][node['mesh']]['primitives']:
                points.extend(world @ Vector(p) for p in source.accessor(p['attributes']['POSITION']))
        for child in node.get('children', []):
            walk(child, world)
    for index in document['scenes'][document.get('scene', 0)]['nodes']:
        walk(index, Matrix.Identity(4))
    return np.array([[min(p[i] for p in points) for i in range(3)],
                     [max(p[i] for p in points) for i in range(3)]])


addon.register()
scene = bpy.context.scene
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
settings = scene.glb_ao
assert settings.samples == 1024
assert settings.resolution == 'AUTO'
resolution_items = settings.bl_rna.properties['resolution'].enum_items
assert resolution_items['64'].value == 0 and resolution_items['128'].value == 1
bounds = (Vector((-64, -64, 0)), Vector((64, 64, 1)))
for fx, fz, expected in ((2, 2, 128), (7, 8, 128), (8, 7, 128), (8, 8, 256),
                         (9, 12, 256), (0, 8, 256), (8, 0, 256), (0, 7, 128)):
    settings.footprint_x, settings.footprint_y = fx, fz
    assert baking.plate_resolution(settings, bounds) == expected, (fx, fz)
for choice in ('64', '128', '256'):
    settings.resolution = choice
    assert baking.plate_resolution(settings, bounds) == int(choice)
settings.footprint_x = settings.footprint_y = 0
settings.resolution = 'AUTO'
print('PASS: automatic plate resolution, independently inferred footprints and explicit overrides')
settings.samples = 8
assert settings.samples == 1024, 'Ray Samples must enforce the 1024 minimum'
for requested in (0, 64, 1024, 1025, 4096):
    rays, samples = baking.sample_budget(requested)
    assert rays <= 128 and samples * rays >= max(1024, requested)
    assert samples * rays < max(1024, requested) + 128
with baking.bake_scene(bpy.context, settings) as (temporary, material, original_scene):
    ao = next(n for n in material.node_tree.nodes if n.type == 'AMBIENT_OCCLUSION')
    assert ao.samples * temporary.cycles.samples == 1024
    assert not temporary.cycles.use_adaptive_sampling
    assert temporary.cycles.time_limit == 0
print('PASS: actual Cycles ray budget is at least 1024 for both bake targets')
for cls in addon.CLASSES:
    if issubclass(cls, bpy.types.Operator):
        operator = getattr(bpy.ops.glb_ao, cls.bl_idname.split('.')[1])
        text = operator.get_rna_type().description
        assert len(text) > 60 and 'undocumented' not in text.lower(), (cls.__name__, text)
from types import SimpleNamespace
explode_descriptions = [addon.GLBAO_OT_explode.description(bpy.context, SimpleNamespace(enabled=enabled))
                        for enabled in (False, True)]
preview_descriptions = [addon.GLBAO_OT_preview.description(bpy.context, SimpleNamespace(mode=mode))
                        for mode in ('AO', 'SHADED', 'RESTORE')]
assert len(set(explode_descriptions)) == 2 and all(len(text) > 80 for text in explode_descriptions)
assert len(set(preview_descriptions)) == 3 and all(len(text) > 80 for text in preview_descriptions)
print('PASS: all panel operators have full tooltips, including each preview/explode mode')
for positions, should_match in (
    ([(0, 0, 0), (.000999, 0, 0)], True),
    ([(0, 0, 0), (.001, 0, 0)], True),
    ([(0, 0, 0), (.001001, 0, 0)], False),
    ([(.00099, 0, 0), (.00101, 0, 0)], True),
    ([(-.00001, 0, 0), (.00001, 0, 0)], True),
    ([(0, 0, 0), (.0008, .0008, 0)], False),
):
    groups = baking.position_groups(np.array(positions, dtype=np.float32))
    assert (groups[0] == groups[1]) == should_match, (positions, groups)
chain = baking.position_groups(np.array([(0, 0, 0), (.00075, 0, 0), (.0015, 0, 0)], dtype=np.float32))
assert len(set(chain)) == 1
print('PASS: 0.001 position epsilon respects Euclidean distance, cell boundaries and transitive groups')
settings.distance = 64
settings.bias = 0
settings.unit_type = 'FLYING'

with tempfile.TemporaryDirectory(prefix='bar_ao_integration_') as folder:
    folder = Path(folder)
    source_path = folder / 'armanac.glb'
    shutil.copy2(REFERENCE_GLB, source_path)
    original = GLB.read(source_path)
    root = addon.load_glb(bpy.context, source_path)
    targets = baking.objects_for_model(bpy.context, settings)
    actual_bounds = np.array(baking.model_bounds(targets, root.matrix_world))
    assert np.allclose(actual_bounds, source_bounds(original), atol=0.0002), (actual_bounds, source_bounds(original))
    assert len(targets) == 4
    try:
        baking.source_alpha(bpy.context, settings)
    except ValueError:
        pass
    else:
        raise AssertionError('Saving without an AO bake must be rejected')
    print('PASS: stable vertex IDs and Recoil Z-up import orientation')

    before_rgb = {}
    for obj in targets:
        layer = obj.data.color_attributes['COLOR_0']
        colors = np.array([list(v.color) for v in layer.data])
        before_rgb[obj] = colors[:, :3].copy()
    assert bpy.ops.glb_ao.bake_vertex() == {'FINISHED'}
    assert_clean(scene)
    assert GLB.read(source_path).digest == original.digest
    for obj in targets:
        rgba = np.array([list(v.color) for v in obj.data.color_attributes['COLOR_0'].data])
        assert np.array_equal(rgba[:, :3], before_rgb[obj]), obj.name
        assert np.isfinite(rgba).all()
        assert np.all((rgba[:, 3] >= 0) & (rgba[:, 3] <= 1))
    values = baking.source_alpha(bpy.context, settings)
    print('AO_RANGE', min(values.values()), max(values.values()))
    assert min(values.values()) < 0.95, 'Expected occluded vertices on sample model'
    assert bpy.ops.glb_ao.update_source() == {'FINISHED'}
    patched = GLB.read(source_path)
    assert_geometry_preserved(original, patched)
    assert patched.document['nodes'] == original.document['nodes']
    for mi, pi, base, count in original.primitives():
        old_idx = original.document['meshes'][mi]['primitives'][pi]['attributes']['COLOR_0']
        new_idx = patched.document['meshes'][mi]['primitives'][pi]['attributes']['COLOR_0']
        assert [v[:3] for v in original.accessor(old_idx)] == [v[:3] for v in patched.accessor(new_idx)]
    assert Path(str(source_path) + '.ao-backup').read_bytes() == REFERENCE_GLB.read_bytes()
    print('PASS: Cycles alpha bake, RGB preservation, color-only source update and backup')

    assert all(o.get('bar_ao_preview_slots') is not None for o in targets)
    baking.restore_preview(targets)
    slots = {o: [(s.link, s.material) for s in o.material_slots] for o in targets}
    for shaded in (False, True):
        baking.preview(bpy.context, settings, shaded)
        baking.restore_preview(targets)
        for obj in targets:
            assert [(s.link, s.material) for s in obj.material_slots] == slots[obj]
    print('PASS: AO and shaded previews restore original materials')

    settings.footprint_x = 3
    settings.footprint_y = 3
    objects_before = set(bpy.data.objects)
    selection_before = list(bpy.context.selected_objects)
    active_before = bpy.context.view_layer.objects.active
    suggested = SimpleNamespace(filepath='')
    with patch.object(addon.ExportHelper, 'invoke', return_value={'RUNNING_MODAL'}):
        assert addon.GLBAO_OT_plate.invoke(suggested, bpy.context, None) == {'RUNNING_MODAL'}
    assert Path(suggested.filepath) == folder / 'armanac_6_6_aoplane.png'
    assert set(bpy.data.objects) == objects_before
    assert list(bpy.context.selected_objects) == selection_before
    assert bpy.context.view_layer.objects.active == active_before
    assert_clean(scene)
    settings.footprint_x, settings.footprint_y = 2, 5
    assert Path(addon.default_plate_filepath(bpy.context)).name == 'armanac_10_10_aoplane.png'
    settings.footprint_x = 1000000
    assert Path(addon.default_plate_filepath(bpy.context)).name == 'armanac_2000000_2000000_aoplane.png'
    settings.footprint_x, settings.footprint_y = 3, 3
    print('PASS: default plate filename includes full X/Z sizes without changing the source scene')

    # An explicit path remains exactly as chosen, including its JSON stem.
    plate_path = folder / 'armanac_aoplane.png'
    assert bpy.ops.glb_ao.bake_plate(filepath=str(plate_path)) == {'FINISHED'}
    assert_clean(scene)
    image = bpy.data.images.load(str(plate_path), check_existing=False)
    pixels = np.array(image.pixels[:]).reshape((128, 128, 4))
    assert np.all(pixels[:, :, :3] == 0)
    assert np.all(pixels[[0, -1], :, 3] == 0) and np.all(pixels[:, [0, -1], 3] == 0)
    assert pixels[:, :, 3].max() > 0.05
    bpy.data.images.remove(image)
    metadata = json.loads(plate_path.with_suffix('.json').read_text())
    assert metadata['world_width'] == 96 and metadata['buildinggrounddecalsizex'] == 6
    assert metadata['image'] == plate_path.name
    print('PASS: automatic 128px RGBA plate, transparent edges, 16-unit decal sizing')

    settings.footprint_x = settings.footprint_y = 8
    large_path = folder / 'large_aoplane.png'
    assert bpy.ops.glb_ao.bake_plate(filepath=str(large_path)) == {'FINISHED'}
    image = bpy.data.images.load(str(large_path), check_existing=False)
    assert tuple(image.size) == (256, 256)
    bpy.data.images.remove(image)
    metadata = json.loads(large_path.with_suffix('.json').read_text())
    assert metadata['world_width'] == 256 and metadata['buildinggrounddecalsizex'] == 16
    assert_clean(scene)
    print('PASS: 8x8 footprint produces an automatic 256px plate')

    # A programmatic export without a filepath gets the same size-aware default,
    # including inferred footprints. The filename must agree with the real bake.
    settings.footprint_x = settings.footprint_y = 0
    auto_path = Path(addon.default_plate_filepath(bpy.context))
    assert bpy.ops.glb_ao.bake_plate(filepath='') == {'FINISHED'}
    assert auto_path.is_file()
    metadata = json.loads(auto_path.with_suffix('.json').read_text())
    sx, sz = metadata['buildinggrounddecalsizex'], metadata['buildinggrounddecalsizey']
    assert auto_path.name == f'armanac_{sx:.15g}_{sz:.15g}_aoplane.png'
    assert metadata['image'] == auto_path.name
    assert metadata['world_width'] == sx * 16 and metadata['world_depth'] == sz * 16
    assert_clean(scene)
    print('PASS: inferred default PNG/JSON filenames agree with the baked dimensions')

    new_path = folder / 'new.glb'
    assert bpy.ops.glb_ao.export_new(filepath=str(new_path)) == {'FINISHED'}
    exported = GLB.read(new_path)
    assert all('COLOR_0' in p['attributes'] for m in exported.document['meshes'] for p in m['primitives'])
    assert all('_BAR_AO_ID' not in p['attributes'] for m in exported.document['meshes'] for p in m['primitives'])
    assert not any('bar_ao_' in k for n in exported.document['nodes'] for k in n.get('extras', {}))
    assert all('glb_ao' not in s.get('extras', {}) for s in exported.document['scenes'])
    assert np.allclose(source_bounds(exported), source_bounds(original), atol=0.0002)
    print('PASS: authoring export retains AO alpha and Z-up geometry, excludes mapping attributes')

    # Native object animation exercises Blender 5 slotted Actions and temporal averaging.
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    root = bpy.data.objects.new('Animated fixture root', None)
    scene.collection.objects.link(root)
    settings.root = root
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 2))
    target = bpy.context.object
    target.name = 'Target'
    target.parent = root
    bpy.ops.mesh.primitive_cube_add(size=2, location=(1.1, 0, 2))
    moving = bpy.context.object
    moving.name = 'Moving occluder'
    moving.parent = root
    moving.keyframe_insert(data_path='location', frame=1)
    moving.location.x = 20
    moving.keyframe_insert(data_path='location', frame=2)
    settings.distance = 8
    settings.walk = False
    scene.frame_set(1)
    baking.bake_vertex(bpy.context, settings)
    a = np.array([v.color[3] for v in target.data.color_attributes['COLOR_0'].data])
    scene.frame_set(2)
    baking.bake_vertex(bpy.context, settings)
    b = np.array([v.color[3] for v in target.data.color_attributes['COLOR_0'].data])
    assert np.max(np.abs(a - b)) > 0.05, 'Moving occluder must affect sampled AO'
    settings.walk = True
    settings.frame_start, settings.frame_end = 1, 3
    settings.sampling = 'FRAMES'
    frame_count, _ = baking.bake_vertex(bpy.context, settings)
    average = np.array([v.color[3] for v in target.data.color_attributes['COLOR_0'].data])
    assert frame_count == 2
    assert np.allclose(average, (a + b) / 2, atol=0.002)
    assert scene.frame_current == 2
    settings.sampling = 'KEYS'
    assert baking.frames_for_bake(bpy.context, settings, [target, moving]) == [1, 2]
    settings.animation_object = moving
    settings.action = moving.animation_data.action
    old_action = moving.animation_data.action
    with baking.action_override(settings, [target, moving]):
        assert moving.animation_data.action == settings.action
    assert moving.animation_data.action == old_action
    print('PASS: evaluated animation, every-frame average, keyframe mode, Action restoration')

    settings.walk = False
    settings.unit_type = 'BUILDING'
    moving['ao_explode'] = True
    before = moving.matrix_world.copy()
    baking.bake_vertex(bpy.context, settings)
    assert moving.matrix_world == before
    assert_clean(scene)
    print('PASS: explode and building blocker leave source transforms intact')

    subdivision = target.modifiers.new('Topology rejection', 'SUBSURF')
    subdivision.levels = 1
    original_material = target.data.color_attributes['COLOR_0'].data[0].color[:]
    try:
        baking.bake_vertex(bpy.context, settings)
    except ValueError as error:
        assert 'topology' in str(error)
    else:
        raise AssertionError('Expected topology-changing modifier rejection')
    assert_clean(scene)
    assert tuple(target.data.color_attributes['COLOR_0'].data[0].color) == original_material
    print('PASS: failure cleanup and no partial AO commit')

    target.modifiers.remove(subdivision)
    # A shared mesh with no original material must survive repeated preview toggles.
    linked = target.copy()
    scene.collection.objects.link(linked)
    baking.preview(bpy.context, settings)
    baking.restore_preview([target, moving, linked])
    assert not any(m.get('bar_ao_preview') for m in bpy.data.materials), [(m.name, m.users) for m in bpy.data.materials if m.get('bar_ao_preview')]
    assert not target.material_slots and not linked.material_slots
    print('PASS: shared-mesh preview cleanup')

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    # Test both plate axis conventions with an off-center asymmetric occluder.
    root = bpy.data.objects.new('Plate axis fixture', None)
    scene.collection.objects.link(root)
    settings.root = root
    settings.unit_type = 'FLYING'
    settings.distance = 32
    settings.resolution = '128'
    bpy.ops.mesh.primitive_cube_add(size=8, location=(12, 8, 4.1))
    obj = bpy.context.object
    obj.parent = root

    # Each zero footprint axis is inferred independently, including offsets,
    # negative coordinates and root scaling in world units at the current pose.
    obj.location = (23, -11, 4.1)
    root.location = (100, -200, 50)
    root.rotation_euler.z = .37
    root.scale = (2, 3, 1)
    bpy.context.view_layer.update()
    with baking.bake_scene(bpy.context, settings) as (temporary, material, original_scene):
        copies, bounds = baking.evaluated_copies(bpy.context, temporary, material, [obj], root, explode=False)
        for fx, fz, side in ((0, 0, 224), (0, 1, 224), (1, 0, 192), (1, 1, 32)):
            settings.footprint_x, settings.footprint_y = fx, fz
            assert baking.current_plate_dimensions(bpy.context, settings) == (side, side), (fx, fz)
            assert baking.plate_dimensions(settings, bounds) == (side, side), (fx, fz)
    assert_clean(scene)
    obj.location = (12, 8, 4.1)
    root.matrix_world = Matrix.Identity(4)
    settings.footprint_x = settings.footprint_y = 0
    bpy.context.view_layer.update()
    print('PASS: zero X/Z footprints fit each axis independently using evaluated model bounds')

    centroids = []
    for compat in (False, True):
        scene['s3ocompat'] = compat
        path = folder / f'plate_axes_{compat}.png'
        baking.bake_plate(bpy.context, settings, str(path))
        image = bpy.data.images.load(str(path), check_existing=False)
        alpha = np.array(image.pixels[:]).reshape((128, 128, 4))[:, :, 3]
        y, x = np.indices(alpha.shape)
        centroids.append(((x * alpha).sum() / alpha.sum(), (y * alpha).sum() / alpha.sum()))
        bpy.data.images.remove(image)
    # Blender's reloaded image buffer has a bottom-up row order. The extra
    # PNG vertical flip puts the +X/+Y occluder in the lower-right quadrant
    # for normal GLBs and the upper-left for S3O-compatible models.
    assert centroids[0][0] > 64 and centroids[0][1] < 63, centroids
    assert centroids[1][0] < 63 and centroids[1][1] > 64, centroids
    assert np.allclose(np.array(centroids[0]) + np.array(centroids[1]), [127, 127], atol=0.01), centroids
    del scene['s3ocompat']
    print('PASS: 128px asymmetric plate orientation in both s3ocompat modes')

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    # Native armature deformation, followed by a preservation-mode GLB import.
    root = bpy.data.objects.new('Skinned fixture root', None)
    scene.collection.objects.link(root)
    settings.root = root
    bpy.ops.object.armature_add(location=(0, 0, 0))
    armature = bpy.context.object
    armature.name = 'AO test armature'
    armature.parent = root
    bpy.ops.mesh.primitive_cube_add(size=4, location=(0, 0, 3))
    skin = bpy.context.object
    skin.name = 'Skinned cube'
    skin.parent = armature
    group = skin.vertex_groups.new(name=armature.data.bones[0].name)
    group.add(list(range(len(skin.data.vertices))), 1, 'REPLACE')
    modifier = skin.modifiers.new('Deform', 'ARMATURE')
    modifier.object = armature
    bone = armature.pose.bones[0]
    bone.location = (0, 0, 0)
    bone.keyframe_insert(data_path='location', frame=1)
    bone.location = (0, 3, 0)
    bone.keyframe_insert(data_path='location', frame=2)
    settings.walk = True
    settings.animation_object = armature
    settings.action = armature.animation_data.action
    settings.frame_start, settings.frame_end = 1, 3
    settings.sampling = 'FRAMES'
    before = skin.data.vertices[0].co.copy()
    baking.bake_vertex(bpy.context, settings)
    assert skin.data.vertices[0].co == before
    skinned_path = folder / 'skinned.glb'
    assert bpy.ops.glb_ao.export_new(filepath=str(skinned_path)) == {'FINISHED'}
    skinned_source = GLB.read(skinned_path)
    assert skinned_source.document.get('skins')
    assert skinned_source.document.get('animations')
    root = addon.load_glb(bpy.context, skinned_path)
    settings.action = None
    settings.animation_object = None
    assert baking.bake_vertex(bpy.context, settings)[0] == 2
    assert bpy.ops.glb_ao.update_source() == {'FINISHED'}
    skinned_result = GLB.read(skinned_path)
    assert skinned_result.document['skins'] == skinned_source.document['skins']
    assert skinned_result.document['animations'] == skinned_source.document['animations']
    assert skinned_result.document['nodes'] == skinned_source.document['nodes']
    assert_clean(scene)
    print('PASS: native armature and imported GLB skinning/animation bake, preserved skins and clips')

    # Root scaling is already part of world-unit extents; it must not scale
    # the plate a second time or make metadata disagree with the image.
    root.scale = (2, 2, 2)
    scene.frame_set(scene.frame_current)
    targets = baking.objects_for_model(bpy.context, settings)
    with baking.bake_scene(bpy.context, settings) as (temporary, material, original_scene):
        copies, bounds = baking.evaluated_copies(bpy.context, temporary, material, targets, root)
        world_bounds = baking.model_bounds(copies.values(), baking.model_frame(root))
        assert np.allclose(bounds, world_bounds)
        plane = baking.add_plane(temporary, material, baking.model_frame(root), 96, 96, 0)
        plane_bounds = baking.model_bounds([plane], baking.model_frame(root))
        assert abs(plane_bounds[1].x - plane_bounds[0].x - 96) < 0.001
    assert_clean(scene)
    print('PASS: root scaling preserves physical plate dimensions')

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    # Two material-separated triangles share positions but have independent
    # vertices, UVs and hard normals. A loose duplicate must not bias AO.
    root = bpy.data.objects.new('Seam fixture root', None)
    scene.collection.objects.link(root)
    settings.root = root
    settings.walk = False
    settings.action = None
    settings.unit_type = 'FLYING'
    settings.bias = 0
    mesh = bpy.data.meshes.new('Split seam mesh')
    mesh.from_pydata([(0, 0, 0), (2, 0, 0), (0, 2, 0),
                      (.0004, 0, 0), (0, 0, 2), (2.0004, 0, 0), (0, 0, 0)], [], [(0, 1, 2), (3, 4, 5)])
    mesh.update()
    obj = bpy.data.objects.new('Split seam target', mesh)
    scene.collection.objects.link(obj)
    obj.parent = root
    uv = mesh.uv_layers.new(name='Split UVs')
    for loop, coords in zip(uv.data, [(0, 0), (1, 0), (0, 1), (.2, .2), (.5, .9), (.8, .2)]):
        loop.uv = coords
    for name in ('Material A', 'Material B'):
        mesh.materials.append(bpy.data.materials.new(name))
    mesh.polygons[1].material_index = 1
    expected = baking.position_visibility(mesh, np.array([0.1, 0.2, 0.3, 0.9, 0.4, 0.8]))
    assert np.allclose(expected, [.5, .5, .3, .5, .4, .5, .5]), expected
    before_coords = [v.co[:] for v in mesh.vertices]
    before_uvs = [v.uv[:] for v in uv.data]
    before_normals = [n.vector[:] for n in mesh.corner_normals]
    for domain in ('CORNER', 'POINT'):
        settings.color_attribute = f'AO_{domain}'
        color = mesh.color_attributes.new(settings.color_attribute, 'FLOAT_COLOR', domain)
        rgba = np.ones((len(color.data), 4), dtype=np.float32)
        rgba[:, :3] = np.arange(len(color.data) * 3).reshape((-1, 3)) / (len(color.data) * 3)
        color.data.foreach_set('color', rgba.ravel())
        before_rgb = np.array([c.color[:3] for c in color.data])
        baking.bake_vertex(bpy.context, settings)
        rgba = np.array([c.color[:] for c in color.data])
        assert np.array_equal(rgba[:, :3], before_rgb)
        if domain == 'CORNER':
            assert rgba[0, 3] == rgba[3, 3] and rgba[1, 3] == rgba[5, 3], rgba
        else:
            assert rgba[0, 3] == rgba[3, 3] == rgba[6, 3] and rgba[1, 3] == rgba[5, 3], rgba
    assert [v.co[:] for v in mesh.vertices] == before_coords
    assert [v.uv[:] for v in uv.data] == before_uvs
    assert [n.vector[:] for n in mesh.corner_normals] == before_normals
    # Normal Blender export splits the mesh into material primitives. The
    # values at their shared positions must still match after re-import/save.
    seam_path = folder / 'seams.glb'
    assert bpy.ops.glb_ao.export_new(filepath=str(seam_path)) == {'FINISHED'}
    source = GLB.read(seam_path)
    root = addon.load_glb(bpy.context, seam_path)
    assert bpy.ops.glb_ao.bake_vertex() == {'FINISHED'}
    assert bpy.ops.glb_ao.update_source() == {'FINISHED'}
    output = GLB.read(seam_path)
    primitive_count = 0
    for mi, model_mesh in enumerate(output.document['meshes']):
        positions, alphas = [], []
        for primitive in model_mesh['primitives']:
            primitive_count += 1
            attributes = primitive['attributes']
            for position, rgba in zip(output.accessor(attributes['POSITION']), output.accessor(attributes['COLOR_0'])):
                positions.append(position)
                alphas.append(rgba[3])
        groups = baking.position_groups(np.array(positions, dtype=np.float32))
        assert len(set(groups)) < len(groups), 'Fixture must contain epsilon-matched vertices'
        for group in set(groups):
            values = [alpha for alpha, g in zip(alphas, groups) if g == group]
            assert len(set(values)) == 1, values
    assert primitive_count == 2
    assert_geometry_preserved(source, output)
    assert_clean(scene)
    print('PASS: epsilon-matched AO is seamless across UVs, normals, corner/point colors and GLB material primitives')

addon.unregister()
print('ALL BLENDER AO INTEGRATION CHECKS PASSED')
