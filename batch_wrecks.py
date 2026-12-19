#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Generate UnitsV2 wreck bundles with the GLB AO add-on's default settings.

Run with ordinary Python 3.11+ (with pcpp installed), not Blender's Python::

    python OBJ2S3O/batch_wrecks.py

Each source is processed in a fresh background Blender process. Outputs, a
JSONL run report and individual Blender logs go under UnitsV2/wrecks. Existing
per-unit outputs are skipped so a rerun never replaces prior work. Use --help
for paths and an optional repeated --unit filter.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import traceback
from uuid import uuid4


ROOT = Path(__file__).resolve().parent
DEFAULT_GAME = ROOT.parent / 'Beyond-All-Reason-Private'
DEFAULT_BLENDER = Path('C:/Program Files/Blender Foundation/Blender 5.2/blender.exe')


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-repo', type=Path, default=DEFAULT_GAME)
    parser.add_argument('--output', type=Path, help='Default: GAME/objects3d/UnitsV2/wrecks')
    parser.add_argument('--blender', default=str(DEFAULT_BLENDER) if DEFAULT_BLENDER.is_file() else 'blender')
    parser.add_argument('--python', default=sys.executable, help='Python 3.11+ with pcpp for inspection')
    parser.add_argument('--unit', action='append', help='Process this unit ID; repeat to select multiple units')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def worker(args):
    import bpy

    sys.path.insert(0, str(ROOT))
    import blender_glb_ao as addon

    addon.register()
    settings = bpy.context.scene.glb_wreck
    settings.workspace = str(args.game_repo)
    settings.python_executable = args.python
    settings.unit = args.unit[0]
    settings.manifest_path = ''
    settings.output_folder = str(args.output)
    for label, operation in (
            ('inspect', bpy.ops.glb_ao.wreck_inspect),
            ('load', bpy.ops.glb_ao.wreck_load_source),
            ('generate', bpy.ops.glb_ao.wreck_generate),
            ('bake and export', bpy.ops.glb_ao.wreck_export_bundle)):
        print(f'{settings.unit}: {label}', flush=True)
        if 'FINISHED' not in operation():
            raise RuntimeError(f'{label} did not finish')
    builder, _ = addon.wreck_ui.helpers()
    import importlib
    validator = importlib.import_module(builder.__package__ + '.validate_bundle')
    manifest_path = args.output / (args.unit[0] + '_dead.json')
    validation = validator.validate(manifest_path)
    print('Bundle validation:', validation['status'], flush=True)


def main(args):
    game = args.game_repo.resolve()
    source = game / 'objects3d' / 'UnitsV2'
    output = (args.output or source / 'wrecks').resolve()
    blender = shutil.which(args.blender) or (args.blender if Path(args.blender).is_file() else None)
    if not source.is_dir():
        raise ValueError(f'UnitsV2 folder not found: {source}')
    if not blender:
        raise ValueError(f'Blender executable not found: {args.blender}; use --blender')
    sources = sorted((p for p in source.iterdir() if p.is_file() and p.suffix.lower() == '.glb'),
                     key=lambda p: p.name.casefold())
    if args.unit:
        wanted = set(args.unit)
        found = {p.stem for p in sources}
        missing = wanted - found
        if missing:
            raise ValueError('Unit GLBs not found: ' + ', '.join(sorted(missing)))
        sources = [p for p in sources if p.stem in wanted]
    if not sources:
        raise ValueError(f'No GLBs found in {source}')
    output.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + uuid4().hex[:8]
    logs = output / ('batch_logs_' + run_id)
    logs.mkdir()
    report_path = output / ('batch_report_' + run_id + '.jsonl')
    failures = 0
    with report_path.open('x', encoding='utf-8', buffering=1) as report:
        for index, source_path in enumerate(sources, 1):
            unit = source_path.stem
            existing = sorted(p.name for p in output.glob(unit + '_dead*') if p.is_file())
            record = {'unit': unit, 'source': str(source_path), 'index': index, 'total': len(sources)}
            if existing:
                record.update(status='skipped_existing', files=existing)
            else:
                log = logs / (unit + '.log')
                command = [str(blender), '--background', '--factory-startup', '--disable-autoexec',
                           '--python-exit-code', '1', '--python', str(Path(__file__).resolve()), '--',
                           '--worker', '--game-repo', str(game), '--output', str(output),
                           '--python', args.python, '--unit', unit]
                print(f'[{index}/{len(sources)}] {unit}: processing', flush=True)
                try:
                    with log.open('x', encoding='utf-8') as stream:
                        completed = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                                   stdin=subprocess.DEVNULL, check=False)
                    record.update(status='success' if completed.returncode == 0 else 'failed',
                                  exit_code=completed.returncode, log=str(log))
                except OSError as error:
                    record.update(status='failed', error=str(error), log=str(log))
                failures += record['status'] == 'failed'
            report.write(json.dumps(record, ensure_ascii=False) + '\n')
            print(f'[{index}/{len(sources)}] {unit}: {record["status"]}', flush=True)
    print(f'Report: {report_path}', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    in_blender = '--' in sys.argv
    args = arguments(sys.argv[sys.argv.index('--') + 1:] if in_blender else sys.argv[1:])
    try:
        if args.worker:
            if not in_blender or not args.unit or len(args.unit) != 1 or args.output is None:
                raise ValueError('Worker requires Blender, exactly one unit, and an output folder')
            worker(args)
        else:
            sys.exit(main(args))
    except Exception:
        traceback.print_exc()
        if in_blender:
            raise
        sys.exit(1)
