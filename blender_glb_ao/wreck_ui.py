# SPDX-License-Identifier: GPL-2.0-or-later
"""Panel adapter; canonical wreck implementation lives in BAR-Dev-MCP's skill."""
import importlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty


def helpers(workspace=None):
    local = Path(__file__).resolve().parents[2]/'BAR-Dev-MCP/skills/bar-generate-wrecks/scripts'
    bundled = Path(__file__).parent/'skills/bar-generate-wrecks/scripts'
    folder = local if (local/'__init__.py').is_file() else bundled
    if not (folder/'__init__.py').is_file():
        raise ValueError('Wreck helpers are missing; reinstall the complete BAR GLB AO Baker ZIP')
    name = '_bar_wreck_helpers'
    # Reload on each operation so skill iteration does not require restarting Blender.
    for key in list(sys.modules):
        if key == name or key.startswith(name+'.'):
            del sys.modules[key]
    spec = importlib.util.spec_from_file_location(name, folder/'__init__.py', submodule_search_locations=[str(folder)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[name] = package
    spec.loader.exec_module(package)
    return importlib.import_module(name+'.wreck_blender'), folder


PATH_FIELDS = ('workspace', 'python_executable', 'manifest_path', 'output_folder')


def remembered_path(name, default=''):
    def get(settings):
        if name in settings:
            return settings[name]
        addon = bpy.context.preferences.addons.get(__package__)
        return getattr(addon.preferences, name) if addon else default
    return get


def remember_path(name):
    def set(settings, value):
        settings[name] = value
        addon = bpy.context.preferences.addons.get(__package__)
        if addon:
            if value and name != 'python_executable':
                value = bpy.path.abspath(value)
            setattr(addon.preferences, name, value)
    return set


class WreckPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__
    workspace: StringProperty(name='Game Repository', subtype='DIR_PATH')
    python_executable: StringProperty(name='Preflight Python', default='python')
    manifest_path: StringProperty(name='Inspection Manifest', subtype='FILE_PATH')
    output_folder: StringProperty(name='Wreck Output Folder', subtype='DIR_PATH')

    def draw(self, context):
        self.layout.label(text='Wreck paths are remembered for new scenes and Blender sessions.')
        for name in PATH_FIELDS:
            self.layout.prop(self, name)


class WreckSettings(bpy.types.PropertyGroup):
    workspace: StringProperty(name='Game Repository', subtype='DIR_PATH',
        get=remembered_path('workspace'), set=remember_path('workspace'),
        description='Choose the game repository containing units, scripts, objects3d and unittextures. '
                    'Inspection reads the intact UnitsV2 GLB, BOS and textures from this repository. '
                    'No Armada or engine checkout is needed; file readers and wreck helpers ship in the add-on')
    python_executable: StringProperty(name='Preflight Python', default='python',
        get=remembered_path('python_executable', 'python'), set=remember_path('python_executable'),
        description='Python 3.11 or newer with pcpp installed, used to inspect the unit script outside Blender. '
                    'Use python if it is on your system PATH, or choose the full path to an interpreter. '
                    'Not needed when you provide an Inspection Manifest')
    unit: StringProperty(name='Unit ID', default='armstump',
        description='The game unit identifier, such as armstump, used to find the matching script, definition '
                    'and intact model. Inspect again after changing it; the inspection and source scene must match')
    manifest_path: StringProperty(name='Inspection Manifest', subtype='FILE_PATH',
        get=remembered_path('manifest_path'), set=remember_path('manifest_path'),
        description='Optional inspection JSON produced by inspect_wreck.py outside Blender. Leave empty to run '
                    'inspection using Preflight Python. The manifest must belong to the Unit ID above')
    output_folder: StringProperty(name='Wreck Output Folder', subtype='DIR_PATH',
        get=remembered_path('output_folder'), set=remember_path('output_folder'),
        description='Choose a staging folder for the finished wreck bundle. Export writes the dead GLB, an editable '
                    'Blender file, ground AO plate and JSON, manifest and integration proposal here. Review the result before adding '
                    'anything to the game')
    seed: IntProperty(name='Seed Override', default=-1, min=-1,
        description='Controls the repeatable random damage pattern. At -1, use the seed from inspection '
                    '(normally derived from the unit ID); enter a nonnegative number to try another variation. '
                    'The same seed and settings produce the same damage')
    rotation_degrees: FloatProperty(name='Rotation Limit (degrees)', default=6, min=0, max=45,
        description='Maximum random rotation in degrees on each axis for surviving pieces, to make the wreck '
                    'look disturbed. The base stays fixed; zero disables these rotations. Confirmed Death Final '
                    'Pose uses the authored pose and skips random rotations')
    displacement_fraction: FloatProperty(name='Displacement Fraction', default=.10, min=0, max=.3,
        description='Maximum distance the surface can be pushed, relative to the intact model\'s largest dimension. '
                    'The default 0.10 allows up to 10% of that dimension; the maximum is 0.30 (30%). '
                    'Vertical movement tapers to zero at ground contact; horizontal movement remains unrestricted')
    patch_coverage: FloatProperty(name='Team-color Damage Coverage', default=.5, min=0, max=1, subtype='FACTOR',
        description='Target fraction of painted surface affected by coherent damage patches that reduce the red '
                    'team-color weight toward 0 (no tint); 1 retains full tint. Zero coverage disables damage. '
                    'Actual coverage is approximate and depends on the mesh')
    patch_scale_fraction: FloatProperty(name='Patch Size Fraction', default=.18, min=.001, max=2,
        description='Approximate scale of the team-color damage pattern relative to the intact model\'s largest '
                    'dimension. Smaller values create finer patches; larger values create broader areas. '
                    'Inspect the result because mesh density affects the visible detail')
    pose_mode: EnumProperty(name='Source Pose', items=[
        ('DEFAULT', 'Default Pose', 'Use a neutral, unanimated source and apply seeded rotations to non-base pieces'),
        ('FINAL_POSE', 'Confirmed Death Final Pose', 'Use the current evaluated pose from a verified death animation; skip random piece rotations')],
        default='DEFAULT', description='Choose how the intact source is posed before damage. Default requires a neutral '
        'source with no active Actions or NLA; it does not invent a collapse pose. For an authored death, set the '
        'verified final frame, select Confirmed Death Final Pose and document its source below')
    pose_evidence: StringProperty(name='Death Pose Evidence',
        description='Required for Confirmed Death Final Pose. Record the source blend, death Action and slot, '
                    'final frame and corresponding Killed script helper so the pose can be checked. '
                    'This field documents your evidence; it does not select or evaluate the animation')
    bake_ao: BoolProperty(name='Bake AO Before Export', default=True,
        description='Bake static vertex AO on the finished wreck before saving, using the GLB AO settings. '
                    'Turn off to skip vertex AO; the ground AO plate is still baked. '
                    'AO is stored in color alpha; Armada PBR rendering of that channel is not yet enabled')
    summary: StringProperty(name='Inspection Result', description='Summary of the most recent inspection or generation in this scene')


class WreckOperator:
    def execute(self, context):
        try:
            return self.run(context)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            import traceback
            traceback.print_exc()
            return {'CANCELLED'}


class WRECK_OT_inspect(WreckOperator, bpy.types.Operator):
    bl_idname = 'glb_ao.wreck_inspect'
    bl_label = 'Inspect Unit for Wreck'
    bl_description = ('Start here after choosing the game repository and unit. Read the matching script, intact GLB, '
                      'unit definition and texture references to identify pieces and the corpse-1 death path. '
                      'Uses Preflight Python with pcpp unless an Inspection Manifest is supplied. '
                      'Shows a summary for review and does not edit game files')

    def run(self, context):
        settings = context.scene.glb_wreck
        _, folder = helpers(settings.workspace)
        if settings.manifest_path:
            manifest = json.loads(Path(bpy.path.abspath(settings.manifest_path)).read_text(encoding='utf-8'))
            if manifest['unit'] != settings.unit:
                raise ValueError('Manifest unit differs from Unit ID')
        else:
            if not settings.workspace:
                raise ValueError('Choose the game repository first')
            args = [settings.python_executable, str(folder/'inspect_wreck.py'), settings.unit,
                    '--game-repo', bpy.path.abspath(settings.workspace)]
            if settings.seed >= 0:
                args.extend(['--seed', str(settings.seed)])
            completed = subprocess.run(args, capture_output=True, text=True, timeout=60, shell=False)
            if completed.returncode:
                raise ValueError(completed.stderr.strip() or completed.stdout.strip())
            manifest = json.loads(completed.stdout)
        context.scene['bar_wreck_inspection'] = json.dumps(manifest)
        settings.summary = f"{len(manifest['model']['pieces'])} nodes; {len(manifest['death']['removed'])} removed; base: {manifest['model']['base']}"
        self.report({'INFO'}, settings.summary)
        return {'FINISHED'}


class WRECK_OT_load(WreckOperator, bpy.types.Operator):
    bl_idname = 'glb_ao.wreck_load_source'
    bl_label = 'Load Intact Source in New Scene'
    bl_description = ('After inspection, import the intact Armada model into a new scene and make it the AO Model Root. '
                      'Your existing scenes and unsaved work remain available. Check the hierarchy and pose here, '
                      'then generate from this intact scene; return to it when trying another damage variation')

    def run(self, context):
        import blender_glb_ao as addon
        if 'bar_wreck_inspection' not in context.scene:
            raise ValueError('Inspect a unit first')
        manifest = json.loads(context.scene['bar_wreck_inspection'])
        old_scene = context.scene
        old_config = {prop.identifier: getattr(old_scene.glb_wreck, prop.identifier)
                      for prop in old_scene.glb_wreck.bl_rna.properties if not prop.is_readonly}
        ao_fields = ('samples', 'distance', 'minimum', 'gain', 'bias', 'ground_z',
                     'footprint_x', 'footprint_y', 'resolution')
        old_ao = {name: getattr(old_scene.glb_ao, name) for name in ao_fields}
        scene = bpy.data.scenes.new(manifest['unit']+' intact source')
        context.window.scene = scene
        try:
            addon.load_glb(context, manifest['source']['authoring_glb'], recoil_z_up=True)
            for name, value in old_ao.items():
                setattr(scene.glb_ao, name, value)
            scene['bar_wreck_inspection'] = json.dumps(manifest)
            for name, value in old_config.items():
                setattr(scene.glb_wreck, name, value)
        except Exception:
            context.window.scene = old_scene
            for obj in list(scene.objects):
                bpy.data.objects.remove(obj, do_unlink=True)
            bpy.data.scenes.remove(scene)
            raise
        return {'FINISHED'}


class WRECK_OT_generate(WreckOperator, bpy.types.Operator):
    bl_idname = 'glb_ao.wreck_generate'
    bl_label = 'Generate Wreck Working Scene'
    bl_description = ('Create a separate working scene from the inspected intact model. Remove pieces identified '
                      'as debris in the corpse-1 path; pieces deleted from the source scene are also omitted. '
                      'Apply the selected seeded deformation and team-color '
                      'damage, and merge the surviving geometry for export. Editable damaged pieces are kept '
                      'in a hidden collection. Inspect the silhouette and damage before exporting')

    def run(self, context):
        import blender_glb_ao as addon
        settings = context.scene.glb_wreck
        module, _ = helpers(settings.workspace)
        if 'bar_wreck_inspection' not in context.scene:
            raise ValueError('Inspect the source unit first')
        manifest = json.loads(context.scene['bar_wreck_inspection'])
        if settings.unit != manifest['unit']:
            raise ValueError('Unit ID changed; inspect again')
        config = {name: getattr(settings, name) for name in ('rotation_degrees', 'displacement_fraction',
                  'patch_coverage', 'patch_scale_fraction', 'pose_mode', 'pose_evidence')}
        config['seed'] = settings.seed if settings.seed >= 0 else manifest['settings']['seed']
        config['ground_z'] = context.scene.glb_ao.ground_z
        previous = {prop.identifier: getattr(settings, prop.identifier)
                    for prop in settings.bl_rna.properties if not prop.is_readonly}
        scene, report = module.generate(context, manifest, context.scene.glb_ao.root, addon, config)
        for name, value in previous.items():
            setattr(scene.glb_wreck, name, value)
        scene.glb_wreck.summary = 'Generated; heap: '+report['heap']['selected']['object']
        self.report({'INFO'}, 'Generated a separate wreck scene; source retained')
        return {'FINISHED'}


class WRECK_OT_export(WreckOperator, bpy.types.Operator):
    bl_idname = 'glb_ao.wreck_export_bundle'
    bl_label = 'Bake AO and Save Wreck Bundle'
    bl_description = ('From the generated wreck scene, bake a ground AO plate and optionally bake static vertex AO; '
                      'save the plate, dead GLB, editable blend, manifest and integration proposal in Wreck Output Folder. '
                      'Review the exported result and proposal before game integration; this does not '
                      'patch UnitDefs or deploy assets. Turn off Bake AO Before Export for quick trials')

    def run(self, context):
        settings = context.scene.glb_wreck
        if not settings.output_folder:
            raise ValueError('Choose a separate wreck output folder')
        module, _ = helpers(settings.workspace)
        report = module.export_bundle(context, bpy.path.abspath(settings.output_folder), settings.bake_ao)
        self.report({'INFO'}, 'Saved '+report['outputs']['glb'])
        return {'FINISHED'}


class WRECK_PT_panel(bpy.types.Panel):
    bl_label = 'Wreck Generation'
    bl_idname = 'WRECK_PT_panel'
    bl_parent_id = 'GLBAO_PT_panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'GLB AO'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout, settings = self.layout, context.scene.glb_wreck
        for name in ('workspace', 'unit', 'python_executable', 'manifest_path'):
            layout.prop(settings, name)
        layout.operator('glb_ao.wreck_inspect')
        if settings.summary:
            layout.label(text=settings.summary)
        layout.operator('glb_ao.wreck_load_source')
        for name in ('seed', 'pose_mode'):
            layout.prop(settings, name)
        if settings.pose_mode == 'FINAL_POSE':
            layout.prop(settings, 'pose_evidence')
        for name in ('rotation_degrees', 'displacement_fraction', 'patch_coverage', 'patch_scale_fraction'):
            layout.prop(settings, name)
        layout.operator('glb_ao.wreck_generate')
        layout.prop(settings, 'output_folder')
        layout.prop(settings, 'bake_ao')
        layout.operator('glb_ao.wreck_export_bundle')
        layout.label(text='PBR dead state; vertex-alpha AO rendering deferred')


CLASSES = (WreckPreferences, WreckSettings, WRECK_OT_inspect, WRECK_OT_load, WRECK_OT_generate, WRECK_OT_export, WRECK_PT_panel)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.glb_wreck = PointerProperty(type=WreckSettings)


def unregister():
    del bpy.types.Scene.glb_wreck
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
