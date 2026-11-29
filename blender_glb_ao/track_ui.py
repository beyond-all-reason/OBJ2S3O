# SPDX-License-Identifier: GPL-2.0-or-later
"""Vehicle-track panel and Blender adapter. Source meshes are read-only."""
import hashlib
import json
from pathlib import Path

import bpy
import numpy as np
from bpy.props import EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ExportHelper
from mathutils import Matrix

from . import baking, tracks


class TrackSettings(bpy.types.PropertyGroup):
    source_normal: StringProperty(name='Source Normal Map', subtype='FILE_PATH',
        description='Optional path to a verified external normal map for the source model. Its path and hash are recorded '
                    'in the recipe for reference; this geometry-only track generator does not sample the map or transfer its detail')
    contact_height: FloatProperty(name='Contact Height', default=1, min=0.001,
        description='Height above Ground Height within which geometry is considered for the track contact. '
                    'The tool projects visible surfaces strictly below this limit and keeps the lowest upward hit; '
                    'raise it if contact geometry is missed, lower it to exclude higher parts')
    forward_axis: EnumProperty(name='Forward', items=[
        ('AUTO', 'From Model Convention', '+Y for s3ocompat, -Y otherwise; verify using an asymmetric model'),
        ('POS_Y', '+Y', 'Model-root +Y is forward and +X is right'),
        ('NEG_Y', '-Y', 'Model-root -Y is forward and -X is right')], default='AUTO',
        description='Choose which model-root direction points forward so the track image has the intended orientation. '
                    'The automatic convention uses +Y for s3ocompat and -Y otherwise. Verify the result with asymmetric geometry')
    padding_percent: FloatProperty(name='Padding Each Side (%)', default=10, min=0, max=100,
        description='Add empty space to each side of the contact across the track, as a percentage of the contact span. '
                    'For example, 10 adds a 10% gutter on both sides. The image remains 256 pixels high, so larger gutters leave fewer pixels for the contact')
    brightness: FloatProperty(name='Soil Brightness', default=0.75, min=0, max=1,
        description='Base brightness encoded in the track BMP for the game to tint. Higher values produce a brighter track; '
                    'Soil Breakup adds variation. This changes the texture, while Track Lifetime Strength controls how long tracks remain')
    opacity: FloatProperty(name='Opacity', default=0.75, min=0, max=1,
        description='Maximum opacity encoded for the projected contact. Lower values make the track more transparent; '
                    'zero makes it invisible. Contact coverage and Soil Breakup also affect the final opacity')
    breakup: FloatProperty(name='Soil Breakup', default=0.15, min=0, max=1,
        description='Amount of seeded brightness and opacity variation in the projected contact. '
                    'Increase for a less uniform soil imprint; zero removes the breakup. It does not invent tread lugs or copy material textures')
    seed: IntProperty(name='Soil Seed', default=0, min=0,
        description='Choose a repeatable variation of the soil breakup. Change the number for a different pattern; '
                    'the same seed and settings reproduce the same image')
    seam_blend: FloatProperty(name='Seam Blend', default=0.08, min=0.01, max=0.25, subtype='FACTOR',
        description='Fraction of each end of the image blended to make the full contact projection repeat more smoothly '
                    'along the travel direction. Increase to soften the join over a wider area, at the cost of changing more of the contact')
    lifetime: FloatProperty(name='Track Lifetime Strength', default=6, min=0.01,
        description='Suggested UnitDef trackstrength recorded in the recipe. It controls how long the track lasts in game; '
                    'it does not change the brightness or opacity encoded in the BMP')
    manifest: StringProperty(name='Last Track Manifest', subtype='FILE_PATH',
        description='Path to the JSON recipe from the last generated track, including source information, '
                    'physical dimensions and proposed UnitDef values')
    summary: StringProperty(name='Track Result', description='Dimensions and proposed stretch from the most recent track generation')


def model_triangles(context):
    settings = context.scene.glb_ao
    if context.mode != 'OBJECT':
        raise ValueError('Generate tracks in Object Mode to preserve pending mesh edits')
    targets = baking.objects_for_model(context, settings)
    sign = 1 if baking.s3o_compatible(settings, context.scene) else -1
    forward = context.scene.glb_tracks.forward_axis
    if forward != 'AUTO':
        sign = 1 if forward == 'POS_Y' else -1
    inverse = baking.model_frame(settings.root).inverted()
    basis = Matrix.Diagonal((sign, sign, 1, 1)) @ inverse
    depsgraph = context.evaluated_depsgraph_get()
    triangles = []
    for obj in targets:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            mesh.calc_loop_triangles()
            matrix = basis @ evaluated.matrix_world
            points = [matrix @ vertex.co for vertex in mesh.vertices]
            triangles.extend([[tuple(points[i]) for i in tri.vertices] for tri in mesh.loop_triangles])
        finally:
            evaluated.to_mesh_clear()
    return np.asarray(triangles, dtype=np.float64), targets, basis, sign


def bake_track(context, filepath):
    triangles, targets, basis, sign = model_triangles(context)
    settings, ao = context.scene.glb_tracks, context.scene.glb_ao
    projection = tracks.project_contact(triangles, ao.ground_z, settings.contact_height,
        settings.padding_percent / 100, 256)
    encoded = tracks.encode_track(projection, settings.brightness, settings.opacity,
        settings.breakup, settings.seed, settings.seam_blend)
    source = ao.root.get('bar_ao_source', '')
    extras = json.loads(ao.root.get('bar_ao_extras', '{}'))
    material_inputs = {'references': {key: extras[key] for key in ('tex1', 'tex2', 's3ocompat') if key in extras},
                       'textures': {}, 'normal_candidates': [], 'normal_used_for_track': False}
    # Read the GLB metadata retained by load_glb, then query the source game's
    # unittextures tree. Filename matches are candidates, not material identity.
    game = next((parent for parent in Path(source).parents if (parent / 'unittextures').is_dir()), None) if source else None
    if game:
        files = [file for file in (game / 'unittextures').rglob('*') if file.is_file()]
        for key in ('tex1', 'tex2'):
            name = Path(extras.get(key, '')).name.casefold()
            material_inputs['textures'][key] = [str(file.resolve()) for file in files if file.name.casefold() == name]
        stem = Path(extras.get('tex1', '')).stem
        for suffix in ('_Color', '_Albedo'):
            if stem.casefold().endswith(suffix.casefold()):
                stem = stem[:-len(suffix)]
                break
        if stem:
            material_inputs['normal_candidates'] = [str(file.resolve()) for file in files
                if file.stem.casefold() == (stem + '_Normal').casefold()]
    if settings.source_normal:
        normal = Path(bpy.path.abspath(settings.source_normal)).resolve()
        if not normal.is_file():
            raise ValueError('Source Normal Map does not exist')
        material_inputs['selected_normal'] = {'path': str(normal),
            'sha256': hashlib.sha256(normal.read_bytes()).hexdigest(),
            'packing': 'not decoded in geometry-only mode; verify effective material before transfer'}
    metadata = {'sources': {'model': source, 'sha256': hashlib.sha256(Path(source).read_bytes()).hexdigest()
                            if source and Path(source).is_file() else None,
                            'blender': bpy.app.version_string, 'root': ao.root.name,
                            'import_sha256': ao.root.get('bar_ao_digest'),
                            'materials': material_inputs,
                            'pieces': [obj.name for obj in targets],
                            'evaluated_triangles_sha256': hashlib.sha256(triangles.tobytes()).hexdigest(),
                            'frame': context.scene.frame_current + context.scene.frame_subframe},
                'coordinates': {'units': 'engine world units', 's3ocompat': baking.s3o_compatible(ao, context.scene),
                                'forward_root_axis': '+Y' if sign == 1 else '-Y',
                                'world_to_track': [list(row) for row in basis],
                                'image_columns': 'increasing forward', 'image_rows': 'increasing right (top to bottom)',
                                'runtime_mapping': 'source-verified; rendered BAR check pending'},
                'settings': {key: getattr(settings, key) for key in
                    ('contact_height', 'padding_percent', 'brightness', 'opacity', 'breakup', 'seed', 'seam_blend', 'lifetime')},
                'appearance': {'mode': 'geometry contact with seeded soil breakup; no material transfer',
                               'encoding': 'RGB BMP: R brightness, G opacity, B zero'}}
    metadata['settings'].update(ground=ao.ground_z, resolution_y=256, resolution_x=encoded.shape[1], supersampling=2,
        repeat_policy='whole contact projection', contact_policy='lowest upward hit strictly below ground + contact_height')
    report, manifest = tracks.save_bundle(bpy.path.abspath(filepath), projection, encoded, metadata)
    settings.manifest = str(manifest)
    settings.summary = f"{encoded.shape[1]} × 256; width {projection['width']:.3f}; stretch {projection['length']/projection['width']:.4f}"
    return report


class TrackOperator:
    def execute(self, context):
        try:
            return self.run(context)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            import traceback
            traceback.print_exc()
            return {'CANCELLED'}


class TRACK_OT_bake(TrackOperator, bpy.types.Operator, ExportHelper):
    bl_idname = 'glb_ao.bake_track'
    bl_label = 'Generate Vehicle Track BMP'
    bl_description = ('Project the visible model geometry near the ground into one repeating track image. '
                      'Choose a destination for the Recoil data BMP; a raw contact PNG and JSON recipe with proposed '
                      'UnitDef values are saved alongside it. Inspect the result and validate it in game. '
                      'The source GLB and game files are not changed')
    filename_ext = '.bmp'
    filter_glob: StringProperty(default='*.bmp', options={'HIDDEN'})

    def invoke(self, context, event):
        if not self.filepath:
            root = context.scene.glb_ao.root
            source = root.get('bar_ao_source', '') if root else ''
            stem = Path(source).stem if source else 'vehicle'
            folder = Path(bpy.data.filepath).parent if bpy.data.filepath else Path(source).parent
            self.filepath = str(folder / 'track_output' / (stem.lower() + '_tracks.bmp'))
        return ExportHelper.invoke(self, context, event)

    def run(self, context):
        bake_track(context, self.filepath)
        self.report({'INFO'}, context.scene.glb_tracks.summary)
        return {'FINISHED'}


class TRACK_PT_panel(bpy.types.Panel):
    bl_label = 'Vehicle Track'
    bl_idname = 'TRACK_PT_panel'
    bl_parent_id = 'GLBAO_PT_panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'GLB AO'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout, settings = self.layout, context.scene.glb_tracks
        layout.prop(context.scene.glb_ao, 'ground_z')
        for name in ('contact_height', 'forward_axis', 'padding_percent',
                     'brightness', 'opacity', 'breakup', 'seed', 'seam_blend', 'lifetime'):
            layout.prop(settings, name)
        layout.prop(settings, 'source_normal')
        layout.label(text='256 px high; width fits physical aspect')
        layout.label(text='One repeat = full contact projection')
        layout.label(text='Geometry + soil breakup; no material transfer')
        layout.operator('glb_ao.bake_track')
        if settings.summary:
            layout.label(text=settings.summary)
        if settings.manifest:
            layout.prop(settings, 'manifest')


CLASSES = (TrackSettings, TRACK_OT_bake, TRACK_PT_panel)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.glb_tracks = PointerProperty(type=TrackSettings)


def unregister():
    del bpy.types.Scene.glb_tracks
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
