# SPDX-License-Identifier: GPL-2.0-or-later
"""Deterministic soil-stamp styling after footprint projection; numpy only at bake time."""
import math

DEFAULTS = {
    'enabled': True,
    'brightness': 0.22,
    'cavity_strength': 0.75,
    'source_detail': 0.15,
    'opacity': 0.75,
    'feather_px': 2.0,
    'mask_gamma': 1.0,
    'grain_strength': 0.25,
    'grain_scale_px': 3.0,
    'seed': 0,
    'imprint_blur_px': 3.0,
    'imprint_depth_ratio': 0.08,
    'normal_blend': 0.65,
    'baked_normal_strength': 0.4,
    'normal_blur_px': 0.6,
}
RANGES = {
    'brightness': (0, 1), 'cavity_strength': (0, 1), 'source_detail': (0, 1),
    'opacity': (0, 1), 'feather_px': (0, 16), 'mask_gamma': (0.1, 4),
    'grain_strength': (0, 1), 'grain_scale_px': (0.25, 16), 'seed': (0, 2147483647),
    'imprint_blur_px': (0, 16), 'imprint_depth_ratio': (0, 0.5),
    'normal_blend': (0, 1), 'baked_normal_strength': (0, 4), 'normal_blur_px': (0, 16),
}


def settings(values=None):
    values = {} if values is None else values
    if not isinstance(values, dict):
        raise ValueError('Footprint postprocess settings must be a JSON object')
    unknown = set(values) - set(DEFAULTS)
    if unknown:
        raise ValueError('Unknown footprint postprocess settings: ' + ', '.join(sorted(unknown)))
    result = {**DEFAULTS, **values}
    if type(result['enabled']) is not bool:
        raise ValueError('enabled must be a boolean')
    for name, (low, high) in RANGES.items():
        value = result[name]
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f'{name} must be finite and in {low}..{high}')
        if name == 'seed' and int(value) != value:
            raise ValueError('seed must be an integer')
        result[name] = int(value) if name == 'seed' else float(value)
    return result


def gaussian(field, sigma):
    import numpy as np
    if sigma <= 0:
        return field.copy()
    radius = max(1, math.ceil(3 * sigma))
    offsets = np.arange(-radius, radius + 1)
    kernel = np.exp(-0.5 * (offsets / sigma) ** 2)
    kernel /= kernel.sum()
    result = field.astype(np.float64, copy=True)
    for axis in (0, 1):
        padding = [(0, 0)] * result.ndim
        padding[axis] = (radius, radius)
        padded = np.pad(result, padding, mode='constant')
        result = np.apply_along_axis(lambda row: np.convolve(row, kernel, mode='valid'), axis, padded)
    return result


def normalize(vectors):
    import numpy as np
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-12)


def process(albedo, normal, physical_size, values=None):
    """Return final RGBA maps and an exact recipe; never change input arrays.

    The height is a negative blurred silhouette. Normal basis is (+forward,
    -right,+up): image rows increase right, so the green derivative is positive.
    Normal alpha is emission and is zero even when artistic styling is disabled.
    """
    import numpy as np
    config = settings(values)
    albedo, normal = np.asarray(albedo), np.asarray(normal)
    if (albedo.ndim != 3 or albedo.shape[-1] != 4 or normal.shape != albedo.shape
            or albedo.dtype != np.uint8 or normal.dtype != np.uint8 or min(albedo.shape[:2]) < 2):
        raise ValueError('Postprocess inputs must be matching 8-bit RGBA maps of at least 2x2')
    size = np.asarray(physical_size, dtype=float)
    if size.shape != (2,) or not np.isfinite(size).all() or np.any(size <= 0):
        raise ValueError('Physical size must be positive [forward_extent, right_extent] in world units')
    mask = albedo[:, :, 3].astype(float) / 255
    if not mask.any():
        raise ValueError('Cannot postprocess an empty contact')
    rows, cols = np.nonzero(mask)
    raw_span = [int(cols.max() - cols.min() + 1), int(rows.max() - rows.min() + 1)]
    recipe = {'algorithm': 'bar.footprint-soil-v1', 'settings': config,
              'raw_contact_pixel_span': raw_span, 'normal_alpha': 'zero; self-illumination disabled',
              'blur_units': 'output pixels (Gaussian sigma)', 'normal_basis': ['+forward', '-right', '+up']}
    color_out, normal_out = albedo.copy(), normal.copy()
    normal_out[:, :, 3] = 0
    if not config['enabled']:
        recipe['appearance'] = 'raw projected RGB and coverage; emission alpha cleared'
        return color_out, normal_out, recipe

    soft = gaussian(mask, config['feather_px'])
    alpha = np.clip(soft, 0, 1) ** config['mask_gamma'] * config['opacity']
    # Keep a transparent texel border for filtering, even at very large sigmas.
    alpha[[0, -1], :] = 0
    alpha[:, [0, -1]] = 0
    color_out[:, :, 3] = np.rint(alpha * 255).astype(np.uint8)
    visible = color_out[:, :, 3] > 0

    imprint = gaussian(mask, config['imprint_blur_px'])
    rim = 4 * imprint * (1 - imprint)
    occlusion = np.clip(0.35 * imprint + 0.85 * rim, 0, 1)
    luma = albedo[:, :, :3].astype(float) @ np.array([0.2126, 0.7152, 0.0722]) / 255
    center = float(np.sum(luma * mask) / mask.sum())
    # Normalize premultiplied samples so empty black RGB cannot stain the rim.
    detail_weight = gaussian(mask, max(0.5, config['feather_px']))
    detail = gaussian((luma - center) * mask, max(0.5, config['feather_px']))
    detail = np.divide(detail, detail_weight, out=np.zeros_like(detail), where=detail_weight > 1e-8)
    rng = np.random.default_rng(config['seed'])
    noise = rng.standard_normal(mask.shape)
    grain = gaussian(noise, config['grain_scale_px']) + 0.3 * gaussian(noise, 0.5)
    grain = np.clip(grain / max(float(grain.std()) * 2.5, 1e-8), -1, 1)
    gray = config['brightness'] * (1 - config['cavity_strength'] * occlusion)
    gray *= np.maximum(0, 1 + config['source_detail'] * detail * 2 + config['grain_strength'] * grain)
    color_out[:, :, :3] = np.rint(np.clip(gray, 0, 1) * 255).astype(np.uint8)[:, :, None]

    spacing = size / (albedo.shape[1], albedo.shape[0])
    contact_short_span = min(raw_span[0] * spacing[0], raw_span[1] * spacing[1])
    depth = config['imprint_depth_ratio'] * contact_short_span
    height = -depth * imprint
    right_gradient, forward_gradient = np.gradient(height, spacing[1], spacing[0])
    imprint_normal = normalize(np.stack((-forward_gradient, right_gradient, np.ones_like(mask)), axis=-1))
    baked = normal[:, :, :3].astype(float) * (2 / 255) - 1
    weight = gaussian(mask, config['normal_blur_px'])
    baked = gaussian(baked * mask[:, :, None], config['normal_blur_px'])
    baked = np.divide(baked, weight[:, :, None], out=np.zeros_like(baked), where=weight[:, :, None] > 1e-8)
    baked[:, :, :2] *= config['baked_normal_strength']
    baked[:, :, 2] = np.maximum(baked[:, :, 2], 1e-4)
    baked = normalize(baked)
    blend = config['normal_blend']
    blended = normalize((1 - blend) * baked + blend * imprint_normal)
    # Let the normal detail fade with the mask as it approaches transparency.
    influence = np.clip(soft, 0, 1)[:, :, None]
    blended = normalize(blended * influence + np.array([0, 0, 1]) * (1 - influence))
    normal_out[:, :, :3] = np.rint(np.clip(blended * 0.5 + 0.5, 0, 1) * 255).astype(np.uint8)
    normal_out[~visible] = (128, 128, 255, 0)
    recipe.update(appearance='dark grayscale cavity/rim with seeded grain, feathered mask and mixed imprint/baked normals',
                  imprint_depth_world_units=depth, final_mask_pixel_span=[
                      int(np.ptp(np.nonzero(visible)[1]) + 1), int(np.ptp(np.nonzero(visible)[0]) + 1)] if visible.any() else [0, 0])
    return color_out, normal_out, recipe
