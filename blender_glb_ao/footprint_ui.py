# SPDX-License-Identifier: GPL-2.0-or-later
"""Blender adapter for isolated left-contact projection; source data is read-only."""
import hashlib
import json
from pathlib import Path
import re

import bpy
from bpy.props import BoolProperty, FloatProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ExportHelper
from mathutils import Vector

from . import baking, footprints, track_ui, tracks


class FootprintSettings(bpy.types.PropertyGroup):
    piece: StringProperty(name='Left Contact Piece',
        description='Exact imported left foot, tarsus, terminal leg or supporting hand; includes its mesh descendants')
    auto_ground: BoolProperty(name='Ground at Sole Minimum', default=True,
        description='Use this contact subtree minimum height as its reference plane without moving geometry')
    occupancy: FloatProperty(name='Image Occupancy', default=0.5, min=0.05, max=0.95,
        description='Fraction of the square image occupied by the longest sole contact span; aspect is preserved')
    manifest: StringProperty(name='Last Footprint Manifest', subtype='FILE_PATH')
    summary: StringProperty(name='Footprint Result')


def bake_footprint(context, filepath):
    ao, settings, material = context.scene.glb_ao, context.scene.glb_footprints, context.scene.glb_tracks
    if ao.root is None:
        raise ValueError('Load a GLB or choose its model root first')
    candidates = [obj for obj in [ao.root, *ao.root.children_recursive] if obj.name == settings.piece]
    if len(candidates) != 1:
        raise ValueError(f'Contact piece not uniquely found under the model root: {settings.piece}')
    piece = candidates[0]
    objects = [obj for obj in [piece, *piece.children_recursive] if obj.type == 'MESH' and len(obj.data.polygons)]
    triangles, targets, basis, sign, surface = track_ui.model_triangles(context, with_material=True, objects=objects)
    projection = footprints.project_footprint(triangles,
        ground=None if settings.auto_ground else ao.ground_z,
        contact_height=material.contact_height, occupancy=settings.occupancy)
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
        'settings': {'resolution': 128, 'occupancy': settings.occupancy, 'supersampling': 2,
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
        'appearance': {'albedo': 'UV-projected unit albedo RGB (sRGB); alpha = contact coverage',
                       'normal': 'projected source normal RGB (Non-Color); alpha = coverage-weighted clamp(1-(height-ground),0,1)',
                       'source_alpha': 'ignored; may encode team color',
                       'underside_normal': 'reflect contact-space Z into upward hemisphere'},
        'handoff': {'widget': 'luaui/Widgets/gfx_decals_gl4.lua', 'table': 'UnitScriptDecalsNames',
                    'proposed_size': {'width': projection['width'], 'height': projection['length']},
                    'size_semantics': 'full padded image extents in world units; shader applies 0.5',
                    'status': 'asset recipe only; no registry, atlas or script edits',
                    'normal_alpha_compatibility': 'current footprint shader treats normal alpha as heat, not depth'}}
    report, manifest = footprints.save_bundle(bpy.path.abspath(filepath), projection, albedo, normal, metadata)
    settings.manifest = str(manifest)
    settings.summary = f"128 × 128; image {projection['width']:.3f} world units; contact {piece.name}"
    return report


class FOOTPRINT_OT_bake(track_ui.TrackOperator, bpy.types.Operator, ExportHelper):
    bl_idname = 'glb_ao.bake_footprint'
    bl_label = 'Generate Left Footprint PNGs'
    bl_description = 'Project only the selected left contact subtree into albedo/coverage and normal/depth PNGs plus metadata'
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
        material = context.scene.glb_tracks
        for field in ('contact_height', 'forward_axis', 'source_albedo', 'flip_albedo_y', 'source_normal', 'normal_y', 'normal_packing'):
            layout.prop(material, field)
        layout.label(text='128 × 128; left contact and descendants only')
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
