# SPDX-License-Identifier: GPL-2.0-or-later
"""Blender adapter for isolated left-contact projection; source data is read-only."""
import hashlib
import json
from pathlib import Path
import re

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ExportHelper
from mathutils import Vector

from . import baking, footprint_postprocess, footprint_resolution, footprints, track_ui, tracks

DEFAULTS = footprint_postprocess.DEFAULTS


class FootprintSettings(bpy.types.PropertyGroup):
    piece: StringProperty(name='Left Contact Piece',
        description='Exact imported left foot, tarsus, terminal leg or supporting hand; includes its mesh descendants')
    auto_ground: BoolProperty(name='Ground at Sole Minimum', default=True,
        description='Use this contact subtree minimum height as its reference plane without moving geometry')
    occupancy: FloatProperty(name='Image Occupancy', default=0.5, min=0.05, max=0.95,
        description='Fraction of the square image occupied by the longest sole contact span; aspect is preserved')
    resolution: EnumProperty(name='Resolution', items=[
        (str(size), f'{size} × {size}', f'Use {size} pixels per side')
        for size in footprint_resolution.RESOLUTIONS
    ], default=str(footprint_resolution.DEFAULT_RESOLUTION),
        description='Pixel dimensions of the square footprint images; physical bounds stay the same')
    postprocess_enabled: BoolProperty(name='Soil Imprint Postprocess', default=DEFAULTS['enabled'],
        description='Style the projection as a dark grayscale soil impression. Normal emission alpha is always zero')
    brightness: FloatProperty(name='Grayscale Brightness', default=DEFAULTS['brightness'], min=0, max=1,
        description='Base grayscale brightness before cavity and grain shading; RGB has no color tint')
    cavity_strength: FloatProperty(name='Cavity / Rim Darkness', default=DEFAULTS['cavity_strength'], min=0, max=1,
        description='Darken the blurred impression and its rim, resembling ambient occlusion')
    source_detail: FloatProperty(name='Source Luminance Detail', default=DEFAULTS['source_detail'], min=0, max=1,
        description='Retain source albedo brightness variation after removing all color; zero ignores source artwork')
    opacity: FloatProperty(name='Mask Opacity', default=DEFAULTS['opacity'], min=0, max=1,
        description='Maximum albedo transparency-mask strength; normal alpha remains zero')
    feather_px: FloatProperty(name='Mask Feather (px)', default=DEFAULTS['feather_px'], min=0, max=16,
        description='Gaussian sigma in output pixels; spreads and softens only the decal mask, without changing physical bounds')
    mask_gamma: FloatProperty(name='Mask Gamma', default=DEFAULTS['mask_gamma'], min=0.1, max=4,
        description='Shape the feathered mask: below one expands faint coverage; above one contracts it')
    grain_strength: FloatProperty(name='Grain Strength', default=DEFAULTS['grain_strength'], min=0, max=1,
        description='Deterministic grayscale soil mottling; zero disables grain')
    grain_scale_px: FloatProperty(name='Grain Scale (px)', default=DEFAULTS['grain_scale_px'], min=0.25, max=16,
        description='Gaussian sigma of the coarse soil mottling in output pixels')
    seed: IntProperty(name='Grain Seed', default=DEFAULTS['seed'], min=0, max=2147483647,
        description='Repeatable random seed for grayscale grain')
    imprint_blur_px: FloatProperty(name='Imprint Blur (px)', default=DEFAULTS['imprint_blur_px'], min=0, max=16,
        description='Gaussian sigma of the sole mask used to create a shallow negative height field')
    imprint_depth_ratio: FloatProperty(name='Imprint Depth / Sole Width', default=DEFAULTS['imprint_depth_ratio'], min=0, max=0.5,
        description='Indentation depth as a fraction of the shorter sole-contact span; physical texel spacing sets normal slopes')
    normal_blend: FloatProperty(name='Imprint Normal Blend', default=DEFAULTS['normal_blend'], min=0, max=1,
        description='Zero uses the adjusted baked normal; one uses the blurred imprint normal; intermediate values mix normalized vectors')
    baked_normal_strength: FloatProperty(name='Baked Normal Strength', default=DEFAULTS['baked_normal_strength'], min=0, max=4,
        description='Scale the baked normal XY components before mixing; zero makes the baked contribution flat')
    normal_blur_px: FloatProperty(name='Baked Normal Blur (px)', default=DEFAULTS['normal_blur_px'], min=0, max=16,
        description='Coverage-weighted Gaussian smoothing of the baked normal to soften detail without edge contamination')
    manifest: StringProperty(name='Last Footprint Manifest', subtype='FILE_PATH')
    summary: StringProperty(name='Footprint Result')


def bake_footprint(context, filepath, export_source=False):
    ao, settings, material = context.scene.glb_ao, context.scene.glb_footprints, context.scene.glb_tracks
    if ao.root is None:
        raise ValueError('Load a GLB or choose its model root first')
    candidates = [obj for obj in [ao.root, *ao.root.children_recursive] if obj.name == settings.piece]
    if len(candidates) != 1:
        raise ValueError(f'Contact piece not uniquely found under the model root: {settings.piece}')
    piece = candidates[0]
    objects = [obj for obj in [piece, *piece.children_recursive] if obj.type == 'MESH' and len(obj.data.polygons)]
    triangles, targets, basis, sign, surface = track_ui.model_triangles(context, with_material=True, objects=objects)
    resolution = int(settings.resolution)
    projection = footprints.project_footprint(triangles,
        ground=None if settings.auto_ground else ao.ground_z,
        contact_height=material.contact_height, resolution=resolution, occupancy=settings.occupancy)
    inputs = {}
    for label, field in (('albedo', 'source_albedo'), ('normal', 'source_normal')):
        value = getattr(material, field)
        if not value:
            raise ValueError(f'Choose a verified Source {label.title()} in the Vehicle Track material controls')
        path = Path(bpy.path.abspath(value)).resolve()
        if not path.is_file():
            raise ValueError(f'Source {label} does not exist: {path}')
        inputs[label] = {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                         'color_space': 'sRGB' if label == 'albedo' else 'Non-Color'}
    inputs['normal'].update(normal_y=material.normal_y, packing=material.normal_packing)
    inputs['albedo']['flip_y'] = material.flip_albedo_y
    albedo, normal = tracks.project_material(projection, *surface,
        track_ui.image_pixels(inputs['albedo']['path']), track_ui.image_pixels(inputs['normal']['path']),
        material.normal_y, material.normal_packing, flip_albedo_y=material.flip_albedo_y)
    raw_hashes = {label: hashlib.sha256(pixels.tobytes()).hexdigest()
                  for label, pixels in (('albedo_rgba', albedo), ('normal_rgba', normal))}
    source_outputs = footprints.save_source_maps(bpy.path.abspath(filepath), albedo, normal) if export_source else None
    values = {name: getattr(settings, 'postprocess_enabled' if name == 'enabled' else name)
              for name in DEFAULTS}
    albedo, normal, postprocess = footprint_postprocess.process(albedo, normal,
        [projection['length'], projection['width']], values)
    postprocess['raw_projected_sha256'] = raw_hashes
    center = Vector((*projection['image_center'], projection['ground']))
    evaluated = piece.evaluated_get(context.evaluated_depsgraph_get())
    to_piece = evaluated.matrix_world.inverted() @ basis.inverted()
    local_center = to_piece @ center
    local_forward = to_piece.to_3x3() @ Vector((0, 1, 0))
    source = ao.root.get('bar_ao_source', '')
    metadata = {
        'sources': {'model': source, 'sha256': hashlib.sha256(Path(source).read_bytes()).hexdigest() if source else None,
                    'blender': bpy.app.version_string, 'piece': piece.name, 'meshes': [obj.name for obj in targets],
                    'materials': inputs, 'frame': context.scene.frame_current + context.scene.frame_subframe,
                    'evaluated_triangles_sha256': hashlib.sha256(triangles.tobytes()).hexdigest(),
                    'evaluated_uv_tbn_sha256': hashlib.sha256(b''.join(data.tobytes() for data in surface)).hexdigest()},
        'settings': {'resolution': resolution, 'occupancy': settings.occupancy, 'supersampling': 2,
                     'auto_ground': settings.auto_ground, 'contact_height': material.contact_height},
        'coordinates': {'units': 'engine world units', 's3ocompat': baking.s3o_compatible(ao, context.scene),
                        'forward_root_axis': '+Y' if sign == 1 else '-Y',
                        'world_to_contact': [list(row) for row in basis],
                        'image_columns': 'increasing forward', 'image_rows': 'increasing right (top to bottom)',
                        'normal_basis': ['+forward', '-right', '+up'],
                        'piece_local_center': list(local_center), 'piece_local_forward': list(local_forward),
                        'piece_local_frame': 'Blender imported piece-local; conversion to Recoil piece-local remains pending',
                        'piece_to_world': [list(row) for row in evaluated.matrix_world],
                        'runtime_mapping': 'source geometry only; rendered calibration pending'},
        'appearance': {'albedo': 'dark grayscale pseudo-AO; feathered mask alpha' if values['enabled'] else 'raw source albedo; contact coverage alpha',
                       'normal': ('mixed baked/imprint normal RGB' if values['enabled'] else 'raw projected normal RGB')
                                 + ' (Non-Color); alpha = 0 (no self-illumination)',
                       'source_alpha': 'ignored; may encode team color',
                       'underside_normal': 'reflect contact-space Z into upward hemisphere'},
        'handoff': {'widget': 'luaui/Widgets/gfx_decals_gl4.lua', 'table': 'UnitScriptDecalsNames',
                    'proposed_size': {'width': projection['width'], 'height': projection['length']},
                    'size_semantics': 'full padded image extents in world units; shader applies 0.5',
                    'status': 'asset recipe only; no registry, atlas or script edits',
                    'normal_alpha_compatibility': 'zero self-illumination, matching the footprint shader'},
        'postprocess': postprocess}
    if source_outputs is not None:
        metadata['source_outputs'] = source_outputs
    report, manifest = footprints.save_bundle(bpy.path.abspath(filepath), projection, albedo, normal, metadata)
    settings.manifest = str(manifest)
    settings.summary = f"{resolution} × {resolution}; image {projection['width']:.3f} world units; contact {piece.name}"
    return report


class FOOTPRINT_OT_bake(track_ui.TrackOperator, bpy.types.Operator, ExportHelper):
    bl_idname = 'glb_ao.bake_footprint'
    bl_label = 'Generate Left Footprint PNGs'
    bl_description = 'Project the left contact and create dark feathered footprint PNGs with mixed imprint/baked normals and zero emission'
    filename_ext = '.png'
    filter_glob: StringProperty(default='*.png', options={'HIDDEN'})

    def invoke(self, context, event):
        if not self.filepath:
            root = context.scene.glb_ao.root
            source = root.get('bar_ao_source', '') if root else ''
            piece = re.sub(r'[^a-z0-9_]', '_', context.scene.glb_footprints.piece.lower()) or 'foot_l'
            self.filepath = str(Path(source).parent / 'footprint_output' / f'f_{Path(source).stem.lower()}_{piece}_a.png')
        return ExportHelper.invoke(self, context, event)

    def run(self, context):
        bake_footprint(context, self.filepath)
        self.report({'INFO'}, context.scene.glb_footprints.summary)
        return {'FINISHED'}


class FOOTPRINT_PT_panel(bpy.types.Panel):
    bl_label = 'Bot Footprint'
    bl_idname = 'FOOTPRINT_PT_panel'
    bl_parent_id = 'GLBAO_PT_panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'GLB AO'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout, settings = self.layout, context.scene.glb_footprints
        layout.prop(settings, 'piece')
        layout.prop(settings, 'auto_ground')
        if not settings.auto_ground:
            layout.prop(context.scene.glb_ao, 'ground_z')
        layout.prop(settings, 'occupancy')
        layout.prop(settings, 'resolution')
        material = context.scene.glb_tracks
        for field in ('contact_height', 'forward_axis', 'source_albedo', 'flip_albedo_y', 'source_normal', 'normal_y', 'normal_packing'):
            layout.prop(material, field)
        layout.separator()
        layout.prop(settings, 'postprocess_enabled')
        style = layout.column()
        style.enabled = settings.postprocess_enabled
        style.label(text='Grayscale and transparency')
        for field in ('brightness', 'cavity_strength', 'source_detail', 'opacity', 'feather_px', 'mask_gamma'):
            style.prop(settings, field)
        style.label(text='Soil grain')
        for field in ('grain_strength', 'grain_scale_px', 'seed'):
            style.prop(settings, field)
        style.label(text='Imprint and baked normals')
        for field in ('imprint_blur_px', 'imprint_depth_ratio', 'normal_blend', 'baked_normal_strength', 'normal_blur_px'):
            style.prop(settings, field)
        layout.label(text='Normal alpha: 0 (no self-illumination)')
        layout.label(text='Left contact and descendants only')
        layout.operator('glb_ao.bake_footprint')
        if settings.summary:
            layout.label(text=settings.summary)
        if settings.manifest:
            layout.prop(settings, 'manifest')


CLASSES = (FootprintSettings, FOOTPRINT_OT_bake, FOOTPRINT_PT_panel)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.glb_footprints = PointerProperty(type=FootprintSettings)


def unregister():
    del bpy.types.Scene.glb_footprints
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
