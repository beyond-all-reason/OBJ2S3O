# SPDX-License-Identifier: GPL-2.0-or-later
"""Vehicle-track panel and Blender adapter. Source meshes are read-only."""
import hashlib
import json
from pathlib import Path

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ExportHelper
from mathutils import Matrix

from . import baking, tracks


class TrackSettings(bpy.types.PropertyGroup):
    source_albedo: StringProperty(name='Source Albedo', subtype='FILE_PATH',
        description='Unit albedo atlas to project through evaluated UVs. Leave empty to resolve a unique GLB tex1 '
                    'reference; choose the effective PBR albedo explicitly when it overrides tex1')
    flip_albedo_y: BoolProperty(name='Flip Albedo Y', default=False,
        description='Sample the source albedo at (U, 1-V) to correct a vertically flipped authoring texture. '
                    'This affects only albedo RGB; contact alpha, normal sampling and depth alpha keep their original orientation')
    source_normal: StringProperty(name='Source Normal Map', subtype='FILE_PATH',
        description='Required verified unit normal atlas to project through evaluated UVs and tangent frames. '
                    'Choose the effective material, not just a similarly named candidate')
    normal_y: EnumProperty(name='Source Normal Y', items=[
        ('OPENGL', 'OpenGL (+Y)', 'Source normal green encodes positive tangent Y'),
        ('DIRECTX', 'DirectX (-Y)', 'Invert source normal green before projection')], default='OPENGL')
    normal_packing: EnumProperty(name='Source Normal Packing', items=[
        ('RGB', 'RGB', 'Read all three normal components'),
        ('RG', 'RG / BC5', 'Reconstruct positive Z from red and green')], default='RGB')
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
    lifetime: FloatProperty(name='Track Lifetime Strength', default=6, min=0.01,
        description='Suggested UnitDef trackstrength recorded in the recipe. It controls how long the track lasts in game; '
                    'it does not change the projected albedo or contact alpha')
    manifest: StringProperty(name='Last Track Manifest', subtype='FILE_PATH',
        description='Path to the JSON recipe from the last generated track, including source information, '
                    'physical dimensions and proposed UnitDef values')
    summary: StringProperty(name='Track Result', description='Dimensions and proposed stretch from the most recent track generation')


def model_triangles(context, with_material=False, objects=None):
    settings = context.scene.glb_ao
    if context.mode != 'OBJECT':
        raise ValueError('Generate tracks in Object Mode to preserve pending mesh edits')
    targets = baking.objects_for_model(context, settings)
    if objects is not None:
        requested = set(objects)
        if not requested or not requested.issubset(set(targets)):
            raise ValueError('Contact pieces must be visible meshes belonging to the configured model')
        targets = [obj for obj in targets if obj in requested]
    sign = 1 if baking.s3o_compatible(settings, context.scene) else -1
    forward = context.scene.glb_tracks.forward_axis
    if forward != 'AUTO':
        sign = 1 if forward == 'POS_Y' else -1
    inverse = baking.model_frame(settings.root).inverted()
    basis = Matrix.Diagonal((sign, sign, 1, 1)) @ inverse
    depsgraph = context.evaluated_depsgraph_get()
    triangles = []
    uvs, normals, tangents, bitangents = [], [], [], []
    for obj in targets:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            mesh.calc_loop_triangles()
            matrix = basis @ evaluated.matrix_world
            points = [matrix @ vertex.co for vertex in mesh.vertices]
            triangles.extend([[tuple(points[i]) for i in tri.vertices] for tri in mesh.loop_triangles])
            if with_material:
                if mesh.uv_layers.active is None:
                    raise ValueError(f'{obj.name}: source mesh has no active UV map')
                mesh.calc_tangents(uvmap=mesh.uv_layers.active.name)
                linear = matrix.to_3x3()
                normal_matrix = linear.inverted().transposed()
                for tri in mesh.loop_triangles:
                    uvs.append([tuple(mesh.uv_layers.active.data[i].uv) for i in tri.loops])
                    normals.append([tuple(normal_matrix @ mesh.corner_normals[i].vector) for i in tri.loops])
                    tangents.append([tuple(linear @ mesh.loops[i].tangent) for i in tri.loops])
                    bitangents.append([tuple(linear @ mesh.loops[i].bitangent) for i in tri.loops])
        finally:
            evaluated.to_mesh_clear()
    result = np.asarray(triangles, dtype=np.float64), targets, basis, sign
    if with_material:
        return (*result, tuple(np.asarray(data, dtype=np.float64) for data in (uvs, normals, tangents, bitangents)))
    return result


def image_pixels(path):
    """Load a private datablock as raw texture data; preserve existing images."""
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        image.colorspace_settings.name = 'Non-Color'
        width, height = image.size
        channels = image.channels
        if not width or not height or channels not in (3, 4):
            raise ValueError(f'Cannot decode source texture as RGB/RGBA: {path}')
        pixels = np.empty(width * height * channels, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        return pixels.reshape(height, width, channels)
    finally:
        bpy.data.images.remove(image)


def bake_track(context, filepath):
    triangles, targets, basis, sign, surface_data = model_triangles(context, with_material=True)
    settings, ao = context.scene.glb_tracks, context.scene.glb_ao
    projection = tracks.project_contact(triangles, ao.ground_z, settings.contact_height,
        settings.padding_percent / 100, 256)
    source = ao.root.get('bar_ao_source', '')
    extras = json.loads(ao.root.get('bar_ao_extras', '{}'))
    material_inputs = {'references': {key: extras[key] for key in ('tex1', 'tex2', 's3ocompat') if key in extras},
                       'textures': {}, 'normal_candidates': [], 'normal_used_for_track': True}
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
    candidates = material_inputs['textures'].get('tex1', [])
    if settings.source_albedo:
        albedo = Path(bpy.path.abspath(settings.source_albedo)).resolve()
    elif len(candidates) == 1:
        albedo = Path(candidates[0])
    else:
        raise ValueError('Choose Source Albedo: the GLB tex1 reference did not resolve to one file')
    if not settings.source_normal:
        raise ValueError('Choose the verified Source Normal Map before projecting track textures')
    normal = Path(bpy.path.abspath(settings.source_normal)).resolve()
    for label, path in (('albedo', albedo), ('normal', normal)):
        if not path.is_file():
            raise ValueError(f'Source {label} does not exist: {path}')
        material_inputs['selected_' + label] = {'path': str(path),
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'color_space': 'sRGB' if label == 'albedo' else 'Non-Color'}
    material_inputs['selected_normal'].update(packing=settings.normal_packing, normal_y=settings.normal_y)
    material_inputs['selected_albedo']['flip_y'] = settings.flip_albedo_y
    albedo_pixels, normal_pixels = tracks.project_material(projection, *surface_data,
        image_pixels(albedo), image_pixels(normal), settings.normal_y, settings.normal_packing,
        flip_albedo_y=settings.flip_albedo_y)
    metadata = {'sources': {'model': source, 'sha256': hashlib.sha256(Path(source).read_bytes()).hexdigest()
                            if source and Path(source).is_file() else None,
                            'blender': bpy.app.version_string, 'root': ao.root.name,
                            'import_sha256': ao.root.get('bar_ao_digest'),
                            'materials': material_inputs,
                            'pieces': [obj.name for obj in targets],
                            'evaluated_triangles_sha256': hashlib.sha256(triangles.tobytes()).hexdigest(),
                            'evaluated_uv_tbn_sha256': hashlib.sha256(b''.join(data.tobytes() for data in surface_data)).hexdigest(),
                            'frame': context.scene.frame_current + context.scene.frame_subframe},
                'coordinates': {'units': 'engine world units', 's3ocompat': baking.s3o_compatible(ao, context.scene),
                                'forward_root_axis': '+Y' if sign == 1 else '-Y',
                                'world_to_track': [list(row) for row in basis],
                                'image_columns': 'increasing forward', 'image_rows': 'increasing right (top to bottom)',
                                'normal_basis': ['+forward', '-right', '+up'],
                                'runtime_mapping': 'image convention recorded; rendered BAR calibration pending'},
                'settings': {key: getattr(settings, key) for key in
                    ('contact_height', 'padding_percent', 'flip_albedo_y', 'normal_y', 'normal_packing', 'lifetime')},
                'appearance': {'mode': 'UV-projected unit albedo and tangent-space source normal',
                               'encoding': 'albedo PNG: sRGB RGB, alpha=contact coverage; normal PNG: raw RGB, alpha=depth',
                               'normal_alpha': 'coverage-weighted clamp(1 - (height - ground), 0, 1); fixed one-world-unit fade',
                               'source_alpha': 'ignored (unit texture alpha can encode team color)',
                               'albedo_uv': '(u, 1-v)' if settings.flip_albedo_y else '(u, v)',
                               'underside_normal': 'reflect track-space Z into upward hemisphere',
                               'seam_policy': 'unmodified full projection; no synthetic seam blend'}}
    metadata['settings'].update(ground=ao.ground_z, resolution_y=256, resolution_x=albedo_pixels.shape[1], supersampling=2,
        repeat_policy='whole contact projection', contact_policy='lowest upward hit strictly below ground + contact_height')
    report, manifest = tracks.save_bundle(bpy.path.abspath(filepath), projection, albedo_pixels, normal_pixels, metadata)
    settings.manifest = str(manifest)
    settings.summary = f"{albedo_pixels.shape[1]} × 256; width {projection['width']:.3f}; stretch {projection['length']/projection['width']:.4f}"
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
    bl_label = 'Generate Vehicle Track PNGs'
    bl_description = ('Project the visible model geometry near the ground into one repeating track image. '
                      'Choose <unit>_tracks_generated.png for projected albedo/contact alpha; _normal.png stores normal RGB and depth alpha '
                      '(opaque at/below ground, transparent at/above one unit). A JSON recipe with proposed '
                      'UnitDef values are saved alongside it. Inspect the result and validate it in game. '
                      'The source GLB and game files are not changed')
    filename_ext = '.png'
    filter_glob: StringProperty(default='*.png', options={'HIDDEN'})

    def invoke(self, context, event):
        if not self.filepath:
            root = context.scene.glb_ao.root
            source = root.get('bar_ao_source', '') if root else ''
            stem = Path(source).stem if source else 'vehicle'
            folder = Path(bpy.data.filepath).parent if bpy.data.filepath else Path(source).parent
            self.filepath = str(folder / 'track_output' / (stem.lower() + '_tracks_generated.png'))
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
        for name in ('contact_height', 'forward_axis', 'padding_percent', 'lifetime'):
            layout.prop(settings, name)
        layout.prop(settings, 'source_albedo')
        layout.prop(settings, 'flip_albedo_y')
        layout.prop(settings, 'source_normal')
        layout.prop(settings, 'normal_y')
        layout.prop(settings, 'normal_packing')
        layout.label(text='256 px high; width fits physical aspect')
        layout.label(text='One repeat = full contact projection')
        layout.label(text='Projected unit albedo + source normal')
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
