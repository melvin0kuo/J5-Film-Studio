#!/usr/bin/env python3
"""Exercise prototype profiles in the native pipeline; no update image emitted."""
import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analyze import transform
from verify_pipeline import run
from build_style_tables import STYLES, TABLE, SIZE, OUT

base = transform((ROOT / 'upstream/J5_0101_patched_v11.1.bin').read_bytes())
warm = (ROOT / 'build/J5_film_warm.decoded.bin').read_bytes()
needle = struct.pack('<9h', 16257, 478, 48, 139, 16192, 53, 137, 462, 15457)
position = warm.find(needle, 0x367558, 0x367606)
if position < 0 or warm.find(needle, position + 1, 0x367606) >= 0:
    raise ValueError('Expected unique existing helper matrix')
rows = []
for name in STYLES:
    image = bytearray(base if name == 'off' else warm)
    table = (OUT / f'{name}.native-table.dat').read_bytes()
    coefficients = (OUT / f'{name}.matrix-q14.dat').read_bytes()
    if len(table) != SIZE or len(coefficients) != 18:
        raise ValueError('Invalid profile data size')
    image[TABLE:TABLE + SIZE] = table
    if name != 'off':
        image[position:position + 18] = coefficients
    for slot in (0, 1):
        for mono, custom in ((0, 0), (1, 0), (0, 1)):
            ptr = 0x15a0df0 + slot * SIZE
            before = run(base, ptr, mono, custom, 128)
            after = run(bytes(image), ptr, mono, custom, 128)
            expected = coefficients if name != 'off' and slot == 0 and mono == 0 and custom == 0 else before[0x1080:0x1092]
            if after[0x1080:0x1092] != expected:
                raise AssertionError(('Incorrect native matrix', name, slot, mono, custom))
            if (slot != 0 or name == 'off') and before != after:
                raise AssertionError(('Unintended output change', name, slot, mono, custom))
            if name != 'off' and slot == 0 and before == after:
                raise AssertionError(('Profile produced no output change', name, mono, custom))
            rows.append(dict(profile=name, slot=slot, mono=mono, custom=custom,
                             changed_bytes=sum(a != b for a, b in zip(before, after)),
                             output_sha256=hashlib.sha256(after).hexdigest()))
report = dict(passed=True, cases=len(rows), native_executions=len(rows)*4,
              scope='Isolated static profile injection, NOT runtime menu switching',
              hardware_validated=False, grain_validated=False,
              caveat='Slot-zero curves also affect monochrome/custom-matrix paths; dynamic selector must gate the complete profile.',
              cases_detail=rows)
(OUT / 'native-verification.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({k: v for k, v in report.items() if k != 'cases_detail'}, indent=2))
