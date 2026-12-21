# SPDX-License-Identifier: GPL-2.0-or-later
"""Left sole discovery and square, paired-PNG footprint export; no Blender API."""
import hashlib
import json
from pathlib import Path
import re

import numpy as np

from . import tracks


from .footprint_contacts import left_contacts
from .footprint_resolution import DEFAULT_RESOLUTION


def project_footprint(triangles, ground=None, contact_height=1.0, resolution=DEFAULT_RESOLUTION,
                      occupancy=0.5, supersampling=2):
    """Fit the longest contact span to half a square image, preserving aspect."""
    triangles = np.asarray(triangles, dtype=np.float64)
    if triangles.size == 0:
        raise ValueError('No foot triangles')
    if not np.isfinite(occupancy) or not 0 < occupancy < 1:
        raise ValueError('Foot occupancy must be strictly between zero and one')
    ground = float(triangles[:, :, 2].min()) if ground is None else float(ground)
    clipped = tracks.clipped_contact(triangles, ground + contact_height)
    low, high = clipped.min(axis=(0, 1)), clipped.max(axis=(0, 1))
    span = high[:2] - low[:2]
    if np.any(span <= 1e-9):
        raise ValueError('Sole contact must have nonzero width and length')
    side = float(span.max() / occupancy)
    center = (low[:2] + high[:2]) / 2
    bounds = np.column_stack((center - side / 2, center + side / 2))
    projection = tracks.project_contact(triangles, ground, contact_height, padding=0,
        resolution=resolution, supersampling=supersampling, resolution_x=resolution, image_bounds=bounds)
    projection.update(ground=ground, contact_size=span.tolist(), image_center=center.tolist(),
                      occupancy=occupancy, gutter_each_side=float((side - span.max()) / 2))
    return projection


def save_source_maps(filepath, albedo, normal):
    """Save the unprocessed projection and its grayscale geometric coverage."""
    path = Path(filepath).resolve()
    if not re.fullmatch(r'f_[a-z0-9_]+_a\.png', path.name):
        raise ValueError('Choose f_<unit>_<left_piece>_a.png')
    if albedo.ndim != 3 or albedo.shape[-1] != 4 or normal.shape != albedo.shape or albedo.dtype != np.uint8 or normal.dtype != np.uint8:
        raise ValueError('Source maps must be matching 8-bit RGBA images')
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = 'source_' + path.stem[:-2]
    outputs = {'albedo': (path.with_name(prefix + '_a.png'), albedo),
               'normal': (path.with_name(prefix + '_n.png'), normal),
               'contact': (path.with_name(prefix + '_contact.png'), np.repeat(albedo[:, :, 3, None], 3, axis=2))}
    result = {}
    for key, (file, pixels) in outputs.items():
        tracks.write_png(file, pixels)
        result[key] = {'path': str(file), 'sha256': hashlib.sha256(file.read_bytes()).hexdigest()}
    return result


def save_bundle(filepath, projection, albedo, normal, metadata):
    path = Path(filepath).resolve()
    if not re.fullmatch(r'f_[a-z0-9_]+_a\.png', path.name):
        raise ValueError('Choose f_<unit>_<left_piece>_a.png')
    expected = (*projection['coverage'].shape, 4)
    if albedo.shape != expected or normal.shape != expected or albedo.dtype != np.uint8 or normal.dtype != np.uint8:
        raise ValueError('Footprint maps must be matching 8-bit RGBA images')
    if normal[:, :, 3].any():
        raise ValueError('Final footprint normal alpha must be zero (self-illumination)')
    path.parent.mkdir(parents=True, exist_ok=True)
    outputs = {'albedo': path, 'normal': path.with_name(path.stem[:-2] + '_n.png')}
    tracks.write_png(outputs['albedo'], albedo)
    tracks.write_png(outputs['normal'], normal)
    report = {'schema': 'bar.ground-decals', 'version': 4, 'mode': 'footprints', **metadata,
        'symmetry': {'assumed': 'left-right', 'generated_side': 'left',
                     'right_handoff': 'Reuse the left pair; if mirrored laterally, flip image rows and negate normal green'},
        'projection': {key: projection[key] for key in ('bounds', 'ground', 'contact_size', 'image_center',
            'width', 'length', 'sample_height_range', 'occupancy')},
        'outputs': {key: {'path': str(file), 'sha256': hashlib.sha256(file.read_bytes()).hexdigest()}
                    for key, file in outputs.items()},
        'stages': {'projection': 'passed', 'encoding': 'passed', 'postprocess': 'passed', 'runtime': 'pending; asset export only'}}
    report['projection']['image_size'] = list(reversed(projection['coverage'].shape))
    manifest = path.with_suffix('.json')
    manifest.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    return report, manifest
