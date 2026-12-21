"""Build the independently installable legacy add-on ZIP; no Blender needed."""
from pathlib import Path
import sys
import zipfile

root = Path(__file__).resolve().parent
package = root / 'blender_glb_ao'
destination = Path(sys.argv[1]) if len(sys.argv) > 1 else root / 'dist' / 'bar_glb_ao_v0.4.9.zip'
skill = root.parent / 'BAR-Dev-MCP' / 'skills' / 'bar-generate-wrecks'
if not (skill / 'scripts' / '__init__.py').is_file():
    raise SystemExit('Packaging requires the canonical BAR-Dev-MCP wreck skill next to OBJ2S3O')
destination.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as archive:
    for name in ('__init__.py', 'glb.py', 'baking.py', 'tracks.py', 'track_ui.py', 'footprint_contacts.py', 'footprint_postprocess.py', 'footprint_resolution.py', 'footprints.py', 'footprint_ui.py', 'wreck_ui.py', 'README.md', 'LICENSE'):
        path = package / name
        archive.write(path, f'blender_glb_ao/{name}')
    # Canonical wreck workflow belongs to BAR-Dev-MCP. Include a portable snapshot
    # in the distribution; installed users only need their game repository.
    archive.write(root / 's3o_info_struct.py', 'blender_glb_ao/s3o_info_struct.py')
    for path in sorted(skill.rglob('*')):
        if path.is_file() and path.suffix in ('.py', '.md', '.yaml') and '__pycache__' not in path.parts:
            archive.write(path, 'blender_glb_ao/skills/bar-generate-wrecks/' + path.relative_to(skill).as_posix())
print(destination)
