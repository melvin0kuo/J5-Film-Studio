#!/usr/bin/env python3
"""Offline data prototype. Outputs are NOT firmware or camera update files."""
import hashlib
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / 'style-data'
TABLE = 0x1520e40
SIZE = 0x4564
CURVES = (0x336, 0x1336, 0x2336, 0x3336)

# Creative starting points, not measured reproductions of branded products.
# Matrix interpretation remains an RGB hypothesis pending camera validation.
STYLES = {
    'off': dict(saturation=1.0, gains=(1., 1., 1.), toe=0., white=1., contrast=0.),
    'fuji_soft': dict(saturation=.88, gains=(.985, 1.015, 1.005), toe=.018, white=.975, contrast=.10),
    'leica_vivid': dict(saturation=1.18, gains=(1.015, .995, .99), toe=0., white=1., contrast=.28),
    'kodak_warm': dict(saturation=.94, gains=(1.035, 1.005, .955), toe=.012, white=.965, contrast=.08),
}

# Native tone knots at 0, 2048, 4096, 6144 and 8192. Independent
# shadow and highlight slopes let the recipes differ in more than contrast.
DEFAULTS_FILE = Path(__file__).resolve().parent / 'film-studio' / 'Defaults.json'
NATIVE_PROFILES = {profile['id']: profile for profile in json.loads(DEFAULTS_FILE.read_text())['profiles']}
TONE_KNOTS = {name: tuple(NATIVE_PROFILES[name]['knots']) for name in STYLES if name != 'off'}


def matrix(spec):
    luma = (.2126, .7152, .0722)
    saturation = spec['saturation']
    return [round(16384 * spec['gains'][r] *
                  ((saturation if r == c else 0) + (1 - saturation) * luma[c]))
            for r in range(3) for c in range(3)]


def tone_segments(name):
    knots = TONE_KNOTS[name]
    differences = [right-left for left, right in zip(knots, knots[1:])]
    # Equal-length monotone Hermite segments share a tangent at each knot.
    slopes = [round((3*differences[0]-differences[1])/2)]
    slopes.extend(round(2*left*right/(left+right))
                  for left, right in zip(differences, differences[1:]))
    slopes.append(round((3*differences[-1]-differences[-2])/2))
    return tuple(
        (slopes[i]+slopes[i+1]-2*delta, 3*delta-2*slopes[i]-slopes[i+1], slopes[i], knots[i])
        for i, delta in enumerate(differences)
    )


def curve(values, name):
    if name == 'off':
        return values
    segments = tone_segments(name)
    result = []
    for value in values:
        if not 0 <= value < 8192:
            raise ValueError('Input is outside the stock tone range')
        index, within = divmod(value, 2048)
        a, b, c, d = segments[index]
        partial = ((a << 8)*within >> 11) + (b << 8)
        partial = (partial*within >> 11) + (c << 8)
        result.append(d + (((partial*within >> 11) + 128) >> 8))
    if not all(0 <= v <= 8190 for v in result):
        raise ValueError('Curve exceeds native range')
    if not all(a <= b for a, b in zip(result, result[1:])):
        raise ValueError('Non-monotonic curve')
    return result


def main():
    source = (ROOT / 'J5_0101.decoded.bin').read_bytes()
    encoded = (ROOT / 'J5_0101.bin').read_bytes()
    if hashlib.sha256(encoded).hexdigest() != '5fae892c396d4213ebf5a4982fa98559c6c79e00f5e6e0cbe6251084cb9b1b04':
        raise ValueError('Unknown stock image')
    import sys
    sys.path.insert(0, str(ROOT))
    from analyze import inspect
    verified, _ = inspect(encoded)
    if verified != source:
        raise ValueError('Decoded source differs from verified stock')
    original = source[TABLE:TABLE + SIZE]
    if len(original) != SIZE:
        raise ValueError('Truncated table')
    OUT.mkdir(exist_ok=True)
    for name in TONE_KNOTS:
        curve(range(8192), name)
    (OUT / 'film-picture-controls.dat').write_bytes(b''.join(
        struct.pack('<4Bbb2x',
                    *(NATIVE_PROFILES[name][key]+128 for key in ('contrast', 'brightness', 'saturation', 'hue')),
                    -NATIVE_PROFILES[name]['warmth'], NATIVE_PROFILES[name].get('tint', 0))
        for name in TONE_KNOTS
    ))
    (OUT / 'film-tone-segments.dat').write_bytes(b''.join(
        struct.pack('<4h', *segment) for name in TONE_KNOTS for segment in tone_segments(name)
    ))
    report = {'status': 'OFFLINE_DATA_ONLY_NOT_FLASHABLE',
              'menu_connected': False, 'grain_implemented_in_camera': False,
              'matrix_channels_hardware_verified': False,
              'grain_control': {'requested': ['off', 'on'], 'default': 'off'},
              'profiles': {}}
    for name, spec in STYLES.items():
        table = bytearray(original)
        endpoints = []
        for offset in CURVES:
            converted = curve(struct.unpack_from('<2048H', original, offset), name)
            struct.pack_into('<2048H', table, offset, *converted)
            endpoints.append([converted[0], converted[-1]])
        q14 = matrix(spec)
        if not all(-32768 <= v <= 32767 for v in q14):
            raise ValueError('Matrix coefficient overflow')
        # Matrix is a separate parameter block, not guessed into the table.
        (OUT / f'{name}.matrix-q14.dat').write_bytes(struct.pack('<9h', *q14))
        (OUT / f'{name}.native-table.dat').write_bytes(table)
        if name == 'off' and table != original:
            raise ValueError('Off must reproduce original table exactly')
        report['profiles'][name] = dict(legacy_matrix_spec=spec, matrix_q14=q14, tone_knots=TONE_KNOTS.get(name),
            endpoints=endpoints, table_length=len(table),
            sha256=hashlib.sha256(table).hexdigest())
    (OUT / 'manifest.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
