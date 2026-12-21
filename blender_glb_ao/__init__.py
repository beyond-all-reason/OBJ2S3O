# SPDX-License-Identifier: GPL-2.0-or-later
bl_info = {
    'name': 'BAR GLB AO Baker',
    'author': 'Beyond All Reason; based on ChrisFloofyKitsune and Beherith AO tooling',
    'version': (0, 4, 9),
    'blender': (5, 2, 0),
    'location': 'View3D > Sidebar > GLB AO',
    'description': 'Bake vertex AO, ground plates, vehicle tracks and bot footprints; generate GLB wreck bundles',
    'category': 'Import-Export',
}

import json
import os
from pathlib import Path
import tempfile

# Blender reloads the package on add-on updates, but caches its submodules.
# Refresh helpers before binding classes and operators to the updated code.
if 'bpy' in locals():
    import importlib
    from . import glb, baking, tracks, track_ui, footprint_contacts, footprint_postprocess, footprint_resolution, footprints, footprint_ui, wreck_ui
    importlib.reload(glb)
    importlib.reload(baking)
    importlib.reload(tracks)
    importlib.reload(track_ui)
    importlib.reload(footprint_contacts)
    importlib.reload(footprint_postprocess)
    importlib.reload(footprint_resolution)
    importlib.reload(footprints)
    importlib.reload(footprint_ui)
    importlib.reload(wreck_ui)

import bpy
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, IntProperty,
                       PointerProperty, StringProperty)
from bpy_extras.io_utils import ImportHelper, ExportHelper

from .glb import GLB, ID_ATTRIBUTE
from . import baking, tracks, track_ui, footprints, footprint_ui, wreck_ui


class GLBAOSettings(bpy.types.PropertyGroup):
    root: PointerProperty(name='Model Root', type=bpy.types.Object,
        description='Top object of the model to bake or export. The tool uses visible, render-enabled mesh objects '
                    'in this hierarchy, including the root if it is a mesh. Load a GLB or use the active hierarchy to set it')
    color_attribute: StringProperty(name='Color Attribute', default='COLOR_0',
        description='Name of the mesh color attribute that receives AO in its alpha channel. Existing RGB is preserved; '
                    'if missing, the active color attribute is copied or white is created. The new GLB exporter writes it as COLOR_0')
    source_axes: EnumProperty(name='File Axes', items=[
        ('RECOIL', 'Recoil / Blender Z Up', 'For Recoil files exported with +Y Up disabled'),
        ('GLTF', 'Standard glTF Y Up', 'For ordinary glTF files')], default='RECOIL',
        description='Choose the coordinate convention of the GLB before loading it. Use Recoil for BAR models exported '
                    'with +Y Up disabled; use standard glTF for ordinary Y-up files. The choice controls how the model is imported')
    unit_type: EnumProperty(name='Unit Type', items=[
        ('BUILDING', 'Building', 'Ground blocker twice the model width and depth'),
        ('MOBILE', 'Mobile', 'Model-size blocker lowered by half the maximum horizontal dimension'),
        ('FLYING', 'Flying', 'No ground blocker'),
        ('WRECK', 'Wreck', 'Static ground blocker; vertices below Ground Height receive zero AO brightness')], default='MOBILE',
        description='Choose the temporary ground blocker used for vertex AO. Building places a broad blocker at Ground Height; '
                    'Mobile lowers a model-sized blocker; Flying uses none; Wreck bakes the current pose without '
                    'walk/explode and fully occludes vertices below Ground Height. '
                    'The blocker is not exported and does not affect plate baking')
    distance: FloatProperty(name='Ray Distance', default=128, min=0.001, soft_max=512,
                            description='How far AO rays search for nearby surfaces, in model world units. '
                                        'Larger values include more distant occluders and produce broader shading; smaller values emphasize local creases')
    samples: IntProperty(name='Ray Samples', default=1024, min=1024, soft_max=8192, max=1048576,
                         description='Minimum rays per vertex corner or plate pixel for each sampled pose. '
                                     'More rays reduce noise but take longer. The minimum is 1024; requests are rounded up to a multiple of 128')
    minimum: FloatProperty(name='Minimum Brightness', default=0, min=0, max=1,
        description='Darkest allowed vertex AO after Gain and Bias. Raise it to keep deep creases from becoming completely black; '
                    '0 allows black and 1 makes all vertex AO white. This does not control the ground plate')
    gain: FloatProperty(name='Gain', default=1, min=0, soft_max=2,
        description='Multiply vertex AO brightness after averaging the sampled poses. Values above 1 brighten the result; '
                    'values below 1 darken it. Bias is added afterward and the result is clamped to Minimum Brightness and 1')
    bias: FloatProperty(name='Bias', default=0.05, min=-1, max=1,
        description='Add this amount to vertex AO brightness after Gain. A positive bias lifts shadows; a negative bias darkens them. '
                    'The result is clamped to Minimum Brightness and 1')
    ground_z: FloatProperty(name='Ground Height', default=0,
                            description='Height of the ground plane in model-root coordinates, or scene coordinates for a generated wreck. '
                                        'Used for the vertex AO blocker, ground plate, track projection and wreck ground contact; '
                                        'set it to the level where the model meets the ground')
    walk: BoolProperty(name='Average Walk Cycle', default=False,
        description='Bake vertex AO over several poses and average the results, useful for moving legs and other animated parts. '
                    'Choose the cycle range and sampling below. Ground plates use the current pose and are not walk-averaged')
    animation_object: PointerProperty(name='Animation Object', type=bpy.types.Object,
                                      description='Armature or animated object that owns the Action Override. '
                                                  'Select this when choosing a different Action to bake; other objects keep their current animation')
    action: PointerProperty(name='Action Override', type=bpy.types.Action,
                           description='Optional Action to use temporarily for the Animation Object during walk averaging. '
                                       'Leave empty to use the current Actions and NLA timeline. Original animation settings are restored afterward')
    frame_start: IntProperty(name='First Frame', default=1,
        description='First frame included in the walk-cycle AO average. Choose the beginning of the repeating cycle, excluding transitions')
    frame_end: IntProperty(name='Closing Frame (Excluded)', default=31,
        description='End of the walk-cycle range, excluded from the average. Set this to the frame where the first pose repeats '
                    'so that pose is not counted twice')
    sampling: EnumProperty(name='Sampling', items=[
        ('FRAMES', 'Every Frame', 'Time average over every integer frame, excluding the closing pose'),
        ('KEYS', 'Keyframes Only', 'Equal-weight average of Action keys in the cycle')], default='FRAMES',
        description='Choose which poses contribute to walk AO. Every Frame includes in-between motion and works with NLA or '
                    'procedural animation; Keyframes Only equally weights Action key times in the selected range')
    footprint_x: IntProperty(name='Footprint X', default=0, min=0,
                             description='Gameplay footprint along X, in 16-world-unit squares, used to size the ground plate. '
                                         'Enter the known footprint or use 0 to estimate this axis from the current visible model bounds')
    footprint_y: IntProperty(name='Footprint Z', default=0, min=0,
                             description='Gameplay footprint along engine Z, in 16-world-unit squares, used to size the ground plate. '
                                         'Enter the known footprint or use 0 to estimate this axis from the current visible model bounds')
    resolution: EnumProperty(name='Resolution', items=[
        ('64', '64 × 64', 'Use 64 pixels per side', 0),
        ('128', '128 × 128', 'Use 128 pixels per side', 1),
        ('256', '256 × 256', 'Use 256 pixels per side', 2),
        ('AUTO', 'Automatic', '128 pixels per side; 256 when both footprint axes are at least 8 squares', 3),
    ], default='AUTO', description='Pixel dimensions of the square ground AO plate. Automatic chooses 128 × 128, '
        'or 256 × 256 when both resolved footprint axes are at least 8 squares. Choose a fixed size to override it; '
        'this changes image detail, not the plate\'s world size')


class SafeOperator:
    def execute(self, context):
        try:
            return self.run(context)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            import traceback
            traceback.print_exc()
            return {'CANCELLED'}


def load_glb(context, filepath, recoil_z_up=True):
    source = GLB.read(filepath)
    if any(image.get('uri') and not image['uri'].startswith('data:')
           for image in source.document.get('images', [])):
        raise ValueError('Embed external images in the GLB before importing it for AO')
    before = set(bpy.data.objects)
    old_selection = list(context.selected_objects)
    old_active = context.view_layer.objects.active
    old_scale = context.scene.unit_settings.scale_length
    root = None
    try:
        with tempfile.TemporaryDirectory(prefix='bar_glb_ao_') as folder:
            path = Path(folder) / Path(filepath).name
            path.write_bytes(source.instrumented(recoil_z_up))
            context.scene.unit_settings.scale_length = 1
            result = bpy.ops.import_scene.gltf(filepath=str(path), merge_vertices=False,
                                               import_shading='NORMALS', bone_heuristic='BLENDER',
                                               disable_bone_shape=True, import_scene_extras=False)
            if 'FINISHED' not in result:
                raise RuntimeError('GLB import cancelled')
        created = set(bpy.data.objects) - before
        if not any(o.type == 'MESH' for o in created):
            raise ValueError('GLB contains no importable triangle meshes')
        root = bpy.data.objects.new(Path(filepath).stem + ' AO Root', None)
        context.collection.objects.link(root)
        for obj in created:
            if obj.parent is None:
                world = obj.matrix_world.copy()
                obj.parent = root
                obj.matrix_world = world
            if obj.type == 'MESH':
                if ID_ATTRIBUTE not in obj.data.attributes:
                    raise ValueError(f'{obj.name}: Blender did not retain source vertex IDs')
                obj.data['bar_ao_signature'] = baking.mesh_signature(obj.data)
                # Blender imports glTF COLOR_0 under the Blender name "Color".
                layer = obj.data.color_attributes.get('Color')
                if layer and 'COLOR_0' not in obj.data.color_attributes:
                    layer.name = 'COLOR_0'
                    for material in obj.data.materials:
                        if material and material.use_nodes:
                            for node in material.node_tree.nodes:
                                if node.type == 'VERTEX_COLOR' and node.layer_name == 'Color':
                                    node.layer_name = 'COLOR_0'
        root['bar_ao_source'] = str(Path(filepath).resolve())
        root['bar_ao_digest'] = source.digest
        scene_index = source.document.get('scene', 0)
        extras = source.document.get('scenes', [{}])[scene_index].get('extras', {})
        root['bar_ao_extras'] = json.dumps(extras)
        root['bar_ao_axes'] = 'RECOIL' if recoil_z_up else 'GLTF'
        bpy.ops.object.select_all(action='DESELECT')
        root.select_set(True)
        context.view_layer.objects.active = root
        context.scene.glb_ao.root = root
        context.scene.glb_ao.color_attribute = 'COLOR_0'
        return root
    except Exception:
        for obj in set(bpy.data.objects) - before:
            mesh = obj.data if obj.type == 'MESH' else None
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        for obj in old_selection:
            obj.select_set(True)
        context.view_layer.objects.active = old_active
        raise
    finally:
        context.scene.unit_settings.scale_length = old_scale


class GLBAO_OT_load(SafeOperator, bpy.types.Operator, ImportHelper):
    bl_idname = 'glb_ao.load'
    bl_label = 'Load GLB for AO'
    bl_description = ('Import a GLB using File Axes and make it the model root for AO baking. '
                      'Retain source vertex IDs so baked alpha can be written back with Update Source GLB. '
                      'The source file is changed only when you save the baked result')
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.glb'
    filter_glob: StringProperty(default='*.glb', options={'HIDDEN'})

    def run(self, context):
        load_glb(context, self.filepath, context.scene.glb_ao.source_axes == 'RECOIL')
        return {'FINISHED'}


class GLBAO_OT_use_active(SafeOperator, bpy.types.Operator):
    bl_idname = 'glb_ao.use_active'
    bl_label = 'Use Active Hierarchy'
    bl_description = ('Set the active object\'s topmost parent as Model Root. '
                      'AO operations include visible, render-enabled meshes in that hierarchy; '
                      'use Export New GLB to save a model authored in Blender')
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):
        root = context.active_object
        if root is None:
            raise ValueError('Select a model object first')
        while root.parent:
            root = root.parent
        context.scene.glb_ao.root = root
        return {'FINISHED'}


class GLBAO_OT_explode(SafeOperator, bpy.types.Operator):
    bl_idname = 'glb_ao.mark_explode'
    bl_label = 'Set Explode on Selected'
    bl_description = ('Set or clear the ao_explode custom property on selected objects. '
                      'Marked objects and their descendants are temporarily separated during vertex AO baking')
    bl_options = {'REGISTER', 'UNDO'}
    enabled: BoolProperty(default=True)

    @classmethod
    def description(cls, context, properties):
        if properties.enabled:
            return ('Set ao_explode=true on selected objects. During vertex AO baking, each marked '
                    'subtree is moved at least 100 units away on temporary copies to prevent other '
                    'pieces occluding it. Original transforms and plate baking are unaffected')
        return ('Set ao_explode=false on selected objects so they remain in place and occlude '
                'the rest of the model during vertex AO baking. Descendants with their own '
                'ao_explode property remain independently marked')

    def run(self, context):
        for obj in context.selected_objects:
            obj['ao_explode'] = self.enabled
        return {'FINISHED'}


class GLBAO_OT_bake(SafeOperator, bpy.types.Operator):
    bl_idname = 'glb_ao.bake_vertex'
    bl_label = 'Bake Vertex AO'
    bl_description = ('Bake AO into Color Attribute alpha on the model\'s visible meshes, preserving RGB. '
                      'Use at least 1024 rays, the selected unit blocker and explode settings; '
                      'average the walk cycle when enabled and unify AO at positions within 0.001 mesh-local units. '
                      'Update Source GLB or Export New GLB saves the result to disk')
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):
        settings = context.scene.glb_ao
        baking.restore_preview(baking.objects_for_model(context, settings))
        frames, meshes = baking.bake_vertex(context, settings)
        baking.preview(context, settings, shaded=False)
        self.report({'INFO'}, f'Baked {meshes} meshes over {frames} pose(s). AO is in color alpha')
        return {'FINISHED'}


class GLBAO_OT_save(SafeOperator, bpy.types.Operator):
    bl_idname = 'glb_ao.update_source'
    bl_label = 'Update Source GLB'
    bl_description = ('Write baked AO alpha back to the GLB loaded through this add-on, preserving RGB, '
                      'geometry, UVs, hierarchy and animation. Keep the first original as .glb.ao-backup '
                      'and reject externally changed files or edited source meshes')

    def run(self, context):
        settings = context.scene.glb_ao
        root = settings.root
        if root is None or not root.get('bar_ao_source'):
            raise ValueError('Load a GLB through this add-on to update it in place')
        source = GLB.read(root['bar_ao_source'])
        if source.digest != root['bar_ao_digest']:
            raise ValueError('Source GLB changed since import; reload it before saving')
        values = baking.source_alpha(context, settings)
        root['bar_ao_digest'] = source.save_alpha(root['bar_ao_source'], values)
        self.report({'INFO'}, 'Updated source GLB colors; original backup retained')
        return {'FINISHED'}


def default_plate_filepath(context):
    settings = context.scene.glb_ao
    width, depth = baking.current_plate_dimensions(context, settings)
    source = settings.root.get('bar_ao_source')
    name = Path(source).stem if source else bpy.path.clean_name(settings.root.name)
    # Decal sizes describe the full plate in 16-unit squares, not its pixels
    # or the unexpanded gameplay footprint. IntProperty footprints keep these
    # values integral; .15g also avoids scientific notation for their full range.
    filename = f'{name}_{width / 16:.15g}_{depth / 16:.15g}_aoplane.png'
    destination = source or bpy.data.filepath
    return str(Path(destination).with_name(filename)) if destination else filename


class GLBAO_OT_plate(SafeOperator, bpy.types.Operator, ExportHelper):
    bl_idname = 'glb_ao.bake_plate'
    bl_label = 'Bake AO Plate PNG'
    bl_description = ('Bake the current model pose onto a ground plate using at least 1024 rays per texel. '
                      'Save a black RGBA PNG with occlusion in alpha, transparent edges and footprint-based '
                      'size in the suggested filename, plus a JSON file with decal dimensions. Walk averaging and exploded positions '
                      'are not used for plates')
    filename_ext = '.png'
    filter_glob: StringProperty(default='*.png', options={'HIDDEN'})

    def invoke(self, context, event):
        root = context.scene.glb_ao.root
        if root:
            try:
                self.filepath = default_plate_filepath(context)
            except Exception as error:
                self.report({'ERROR'}, str(error))
                return {'CANCELLED'}
        return ExportHelper.invoke(self, context, event)

    def run(self, context):
        settings = context.scene.glb_ao
        if not self.filepath:
            self.filepath = default_plate_filepath(context)
        width, depth = baking.bake_plate(context, settings, self.filepath)
        metadata = {
            'image': Path(self.filepath).name,
            'world_width': width, 'world_depth': depth,
            'center': [0, 0],
            'buildinggrounddecalsizex': width / 16,
            'buildinggrounddecalsizey': depth / 16,
            'buildinggrounddecalalpha': 1,
            'usebuildinggrounddecal': True,
            's3ocompat': baking.s3o_compatible(settings, context.scene),
            'uv_axes': 'engine +X, engine -Z',
            'note': 'Place size-named PNGs in unittextures/decals or unittextures/decals_features for automatic AO plate discovery. Custom filenames need explicit decal parameters. Do not additionally flip the source PNG.',
        }
        Path(self.filepath).with_suffix('.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf8')
        self.report({'INFO'}, f'Saved {width:g} × {depth:g} unit plate and decal-size JSON')
        return {'FINISHED'}


class GLBAO_OT_preview(SafeOperator, bpy.types.Operator):
    bl_idname = 'glb_ao.preview'
    bl_label = 'Preview AO'
    bl_description = ('Inspect baked color alpha with temporary AO preview materials, '
                      'or restore the original model materials')
    mode: EnumProperty(items=[
        ('AO', 'AO Only', 'Show baked color alpha as grayscale using temporary materials'),
        ('SHADED', 'Shaded AO', 'Multiply baked alpha into copied Principled material base colors'),
        ('RESTORE', 'Restore Materials', 'Restore material assignments saved before AO preview')])

    @classmethod
    def description(cls, context, properties):
        if properties.mode == 'AO':
            return ('Show the model\'s baked color alpha as grayscale: black is occluded, white is unoccluded. '
                    'Use temporary emission materials and switch the viewport to Material Preview; '
                    'Restore Materials returns the original assignments')
        if properties.mode == 'SHADED':
            return ('Preview baked AO by multiplying color alpha into copied Principled material base colors. '
                    'Use grayscale AO for materials without a Principled shader and switch to Material '
                    'Preview. Restore Materials returns the original assignments')
        return ('Restore the model\'s material assignments from before AO preview and remove unused '
                'temporary preview materials. Baked vertex alpha is retained')

    def run(self, context):
        settings = context.scene.glb_ao
        if self.mode == 'RESTORE':
            baking.restore_preview(baking.objects_for_model(context, settings))
        else:
            baking.preview(context, settings, self.mode == 'SHADED')
        return {'FINISHED'}


class GLBAO_OT_export(SafeOperator, bpy.types.Operator, ExportHelper):
    bl_idname = 'glb_ao.export_new'
    bl_label = 'Export New GLB'
    bl_description = ('Export the model hierarchy through Blender\'s GLB exporter with +Y Up disabled, '
                      'custom properties, tangents and the selected color attribute as COLOR_0. '
                      'Restore preview materials first and exclude AO helper data. This regenerates '
                      'the file; use Update Source GLB to preserve an originally loaded file')
    filename_ext = '.glb'
    filter_glob: StringProperty(default='*.glb', options={'HIDDEN'})

    def run(self, context):
        settings = context.scene.glb_ao
        root = settings.root
        if root is None:
            raise ValueError('Choose a model root first')
        if root.get('bar_ao_source') and Path(self.filepath).resolve() == Path(root['bar_ao_source']).resolve():
            raise ValueError('Use Update Source GLB for the original file, or choose a different export name')
        targets = baking.objects_for_model(context, settings)
        baking.restore_preview(targets)
        for obj in targets:
            baking.color_layer(obj.data, settings.color_attribute)
        previous_selection = list(context.selected_objects)
        previous_active = context.view_layer.objects.active
        objects = [root, *root.children_recursive]
        # Include armatures referenced by meshes, even if outside the hierarchy.
        objects = list(dict.fromkeys(objects + [m.object for o in targets for m in o.modifiers
                                               if m.type == 'ARMATURE' and m.object]))
        hidden_properties = []
        scene_properties = {}
        wreck = bool(root.get('bar_wreck_generated'))
        original_mesh = export_mesh = None
        original_slots = []
        temporary_path = None
        try:
            if wreck:
                # Material slots split a joined Blender mesh into glTF primitives.
                # Recoil currently misreads their indices, so export a disposable
                # material-free mesh. The editable scene keeps every slot.
                if root.type != 'MESH' or targets != [root]:
                    raise ValueError('A generated wreck must have one export mesh')
                original_mesh = root.data
                original_slots = [(slot.link, slot.material) for slot in root.material_slots]
                export_mesh = original_mesh.copy()
                root.data = export_mesh
                export_mesh.materials.clear()
                for polygon in export_mesh.polygons:
                    polygon.material_index = 0
                fd, temporary_path = tempfile.mkstemp(suffix='.glb', dir=str(Path(self.filepath).resolve().parent))
                os.close(fd)
            for owner in [context.scene, *objects, *(o.data for o in targets)]:
                for name in list(owner.keys()):
                    if name.startswith(('bar_ao_', 'bar_wreck_', 'bar_track_')):
                        hidden_properties.append((owner, name, owner[name]))
            source_extras = json.loads(root.get('bar_ao_extras', '{}'))
            for name in ('tex1', 'tex2', 's3ocompat', 'midpos', 'mins', 'maxs', 'radius', 'height', 'fliptextures', 'invertteamcolor'):
                if name in source_extras and name not in context.scene:
                    scene_properties[name] = None
                    context.scene[name] = source_extras[name]
            for owner, name, value in hidden_properties:
                del owner[name]
            bpy.ops.object.select_all(action='DESELECT')
            for obj in objects:
                if obj.visible_get(view_layer=context.view_layer) and not obj.hide_render:
                    obj.select_set(True)
            result = bpy.ops.export_scene.gltf(
                filepath=temporary_path if wreck else self.filepath, export_format='GLB', use_selection=True, use_active_scene=True,
                export_yup=False, export_extras=True, export_tangents=True,
                export_vertex_color='NAME', export_vertex_color_name=settings.color_attribute,
                export_active_vertex_color_when_no_material=True, export_all_vertex_colors=False,
                export_attributes=False, export_apply=False)
            if 'FINISHED' not in result:
                raise RuntimeError('GLB export cancelled')
            # Blender 5.2 exports registered Scene property groups as system
            # extras even when absent from scene.keys(). Strip our UI state
            # from this NEW authoring export, without touching geometry.
            output_path = Path(temporary_path if wreck else self.filepath)
            output = GLB.read(output_path)
            if wreck:
                output.validate_wreck_geometry()
            for scene in output.document.get('scenes', []):
                for name in ('glb_ao', 'glb_wreck', 'glb_tracks', 'glb_footprints'):
                    scene.get('extras', {}).pop(name, None)
            output_path.write_bytes(output.encode(output.document, output.binary))
            if wreck:
                os.replace(temporary_path, self.filepath)
        finally:
            for owner, name, value in hidden_properties:
                owner[name] = value
            for name in scene_properties:
                del context.scene[name]
            if original_mesh is not None:
                root.data = original_mesh
                for slot, (link, material) in zip(root.material_slots, original_slots):
                    slot.link = link
                    if link == 'OBJECT':
                        slot.material = material
                if export_mesh is not None:
                    bpy.data.meshes.remove(export_mesh)
            if temporary_path and os.path.exists(temporary_path):
                os.remove(temporary_path)
            bpy.ops.object.select_all(action='DESELECT')
            for obj in previous_selection:
                obj.select_set(True)
            context.view_layer.objects.active = previous_active
        self.report({'INFO'}, 'Exported GLB with +Y Up disabled and AO color alpha')
        return {'FINISHED'}


class GLBAO_PT_panel(bpy.types.Panel):
    bl_label = 'GLB Ambient Occlusion'
    bl_idname = 'GLBAO_PT_panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'GLB AO'

    def draw(self, context):
        layout = self.layout
        settings = context.scene.glb_ao
        layout.prop(settings, 'source_axes')
        layout.operator('glb_ao.load', icon='IMPORT')
        layout.prop(settings, 'root')
        layout.operator('glb_ao.use_active')
        layout.prop(settings, 'color_attribute')
        box = layout.box()
        box.label(text='Vertex AO')
        for name in ('unit_type', 'ground_z', 'distance', 'samples', 'minimum', 'gain', 'bias'):
            box.prop(settings, name)
        row = box.row(align=True)
        row.operator('glb_ao.mark_explode', text='Mark Selected').enabled = True
        row.operator('glb_ao.mark_explode', text='Clear Selected').enabled = False
        box.label(text='Explode: selected objects + descendants')
        box.prop(settings, 'walk')
        if settings.walk:
            for name in ('animation_object', 'action', 'frame_start', 'frame_end', 'sampling'):
                box.prop(settings, name)
        box.operator('glb_ao.bake_vertex')
        row = box.row(align=True)
        row.operator('glb_ao.preview', text='AO Only').mode = 'AO'
        row.operator('glb_ao.preview', text='Shaded AO').mode = 'SHADED'
        box.operator('glb_ao.preview', text='Restore Materials').mode = 'RESTORE'
        layout.operator('glb_ao.update_source', icon='FILE_TICK')
        layout.operator('glb_ao.export_new', icon='EXPORT')
        box = layout.box()
        box.label(text='Ground AO Plate')
        for name in ('footprint_x', 'footprint_y', 'resolution'):
            box.prop(settings, name)
        box.prop(settings, 'samples')
        box.operator('glb_ao.bake_plate')


CLASSES = (GLBAOSettings, GLBAO_OT_load, GLBAO_OT_use_active, GLBAO_OT_explode,
           GLBAO_OT_bake, GLBAO_OT_save, GLBAO_OT_plate, GLBAO_OT_preview,
           GLBAO_OT_export, GLBAO_PT_panel)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.glb_ao = PointerProperty(type=GLBAOSettings)
    track_ui.register()
    footprint_ui.register()
    wreck_ui.register()


def unregister():
    footprint_ui.unregister()
    wreck_ui.unregister()
    track_ui.unregister()
    for obj in list(bpy.data.objects):
        if obj.type == 'MESH' and obj.get('bar_ao_preview_slots') is not None:
            baking.restore_preview([obj])
    del bpy.types.Scene.glb_ao
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
