#!/usr/bin/env python3
"""Run consecutive selections through the actual J5 color code in one emulator."""
import hashlib
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze import ROOT, transform
from build_style_tables import OUT as STYLE_DATA, SIZE, STYLES
from verify_pipeline import P, AUX, PTR, OUT, PAIR, run
from style_switch_model import entry_points, open_camera
from verify_package_layout import IDENTITY_MATRIX, expected_native_parameters

BASE_TABLE = 0x15a0df0
CANARY = b'J5_GUARD_16BYTES'
# Stage 2 resets these nine notification bytes on every call (0x1b4fa).
# Cached operations may leave them clear while reusing valid payload data.
DIRTY_START = 0x3000 + 0x62aa
DIRTY_END = DIRTY_START + 9


def payload(output):
    return output[:DIRTY_START] + output[DIRTY_END:]


def baseline(image, slot, mono, custom):
    return run(image, BASE_TABLE + slot * SIZE, mono, custom, 128)


def camera_parameters(slot=0, mono=0, custom=0):
    table = BASE_TABLE + slot * SIZE
    params = bytearray(0xa0)
    params[0] = custom
    params[0x20] = mono
    struct.pack_into('<9h', params, 2, 16384, 0, 0, 0, 16384, 0, 0, 0, 16384)
    struct.pack_into('<H', params, 0x1e, 1)
    params[0x21:0x2a] = bytes([3, 3] + [128] * 7)
    struct.pack_into('<I', params, 0x2c, table)
    return params


def capture(camera, call, slot=0, mono=0, custom=0):
    params = camera_parameters(slot, mono, custom)
    camera.mem_write(P, bytes(params))
    camera.mem_write(PTR, struct.pack('<IIII', OUT, OUT+0x1000, OUT+0x2000, OUT+0x3000))
    guards = (P-16, P+len(params), OUT-16, OUT+0xa000)
    for address in guards:
        camera.mem_write(address, CANARY)
    call(0xe298, P, AUX, PTR)
    camera.mem_write(PAIR, struct.pack('<II', BASE_TABLE + slot * SIZE, OUT + 0x1000 + 0x1ec))
    call(0xe2ea, PAIR, PTR + 12, 0)
    assert all(bytes(camera.mem_read(address, 16)) == CANARY for address in guards)
    assert bytes(camera.mem_read(P, len(params))) == bytes(params)
    return bytes(camera.mem_read(OUT, 0xa000))


def verify_grain(camera, call):
    address = 0x40020000
    original = bytes((16, 128, 128, 128, 235, 128, 0, 128, 255, 128)) * 48
    guarded = CANARY + original + CANARY
    results = {}
    for style in (0, 1, 2, 3):
        call('set_style', style)
        for enabled in (0, 1):
            call('set_grain', enabled)
            camera.mem_write(address, guarded)
            call('grain_luma_row', address + len(CANARY), len(original)//2, 2, 7213)
            output = bytes(camera.mem_read(address, len(guarded)))
            assert output[:16] == output[-16:] == CANARY, 'Grain changed the boundary guard'
            data = output[16:-16]
            assert data[1::2] == original[1::2], 'Grain changed interleaved chroma'
            changes = [a-b for a, b in zip(data[::2], original[::2])]
            if enabled:
                assert max(changes) == 3 and min(changes) == -3
                assert any(changes), 'Enabled grain did not change luminance'
            else:
                assert data == original, 'Disabled grain changed the buffer'
            results.setdefault(enabled, data)
            assert data == results[enabled], 'Grain depends on color setting'
    call('set_grain', 1)
    for count, step in ((0, 1), (24, 0), (24, 3)):
        camera.mem_write(address, guarded)
        call('grain_luma_row', address + len(CANARY), count, step, 0)
        assert bytes(camera.mem_read(address, len(guarded))) == guarded
    # Also test contiguous luma and a different seed.
    camera.mem_write(address, guarded)
    call('grain_luma_row', address+16, len(original), 1, 1234)
    different = bytes(camera.mem_read(address, len(guarded)))
    assert different[:16] == different[-16:] == CANARY
    assert different[16:-16] != results[1]


def verify_capture_callers(image, entries):
    """Exercise both real call sites, including the patched stack handoff."""
    manager = 0x809326e4
    state_address = 0x40023000
    temporary_config = 0x40024000
    option_value = 0x40025000
    live = 0x81072df4
    for entry, pair, matrix, tone in (
        (0x368596, manager+0x48, OUT+0x1080, OUT+0x3000),
        (0x3669a4, manager+0x50, live+0x100, live+0x2f0),
    ):
        camera, call = open_camera(image, entries, menu=True)
        camera.mem_write(manager+0x3c, struct.pack('<III', state_address, 0, temporary_config))
        camera.mem_write(PTR, struct.pack('<IIII', OUT, OUT+0x1000, OUT+0x2000, OUT+0x3000))
        params = bytearray(0xa0)
        struct.pack_into('<H', params, 0x1e, 1)
        params[0x21:0x2a] = bytes([3, 3]+[128]*7)
        struct.pack_into('<I', params, 0x2c, BASE_TABLE)
        camera.mem_write(state_address+0x268, bytes(params))
        expected_params = bytearray(params)
        if entry == 0x368596:
            # Stock instruction at 0x368626 sets this processing byte.
            expected_params[0x90] = 1
        for style in (0, 1, 2, 3, 0):
            name = tuple(STYLES)[style]
            camera.mem_write(option_value, struct.pack('<I', style))
            assert call(0x367588, 0, 0x445, option_value) == 0xf0000000
            # The preview path rotates among three buffers. Keep the fixture
            # on the first buffer so its previous state exercises the cache.
            camera.mem_write(manager+0x1c, bytes(4))
            call(entry, PTR)
            assert bytes(camera.mem_read(pair, 4)) == struct.pack('<I', BASE_TABLE)
            coefficients = struct.pack('<9h', *IDENTITY_MATRIX)
            curve_table = (STYLE_DATA/f'{name}.native-table.dat').read_bytes()
            assert bytes(camera.mem_read(matrix, 18)) == coefficients, (entry, name)
            assert bytes(camera.mem_read(tone+0xd2, 4096)) == curve_table[0x2336:0x3336], (entry, name)
            assert bytes(camera.mem_read(state_address+0x268, len(params))) == bytes(expected_params), (entry, name)


def main():
    base = transform((ROOT / 'upstream/J5_0101_patched_v11.1.bin').read_bytes())
    entries = entry_points()
    camera, call = open_camera(base, entries)
    original = baseline(base, 0, 0, 0)
    expected = {}
    for style, name in enumerate(STYLES):
        if style == 0:
            expected[style] = original
            continue
        reference = bytearray(base)
        table = (STYLE_DATA / f'{name}.native-table.dat').read_bytes()
        start = BASE_TABLE - 0x7ffb0
        reference[start:start + SIZE] = table
        expected[style] = run(
            bytes(reference), BASE_TABLE, 0, 0, 128,
            camera_info=expected_native_parameters(camera_parameters(), style),
        )
    rows = []
    for style, grain in ((0, 0), (1, 0), (2, 0), (2, 1), (3, 1), (1, 1), (0, 1), (0, 0)):
        assert call('set_style', style) == 1, 'Style selector rejected a valid value'
        assert call('set_grain', grain) == 1, 'Grain selector rejected a valid value'
        assert call('get_style') == style and call('get_grain') == grain
        result = capture(camera, call)
        assert payload(result) == payload(expected[style]), f'Native output does not match style {style}'
        if rows and style != rows[-1]['style']:
            assert result[DIRTY_START:DIRTY_END] == expected[style][DIRTY_START:DIRTY_END]
        rows.append(dict(style=style, grain_setting=grain, output_sha256=hashlib.sha256(result).hexdigest()))
    assert len({v for v in expected.values()}) == 4, 'Profiles must produce distinct output'
    assert call('set_style', 4) == 0 and call('get_style') == 0
    assert call('set_grain', 2) == 0 and call('get_grain') == 0
    call('set_style', 3)
    for slot, mono, custom in ((1, 0, 0), (0, 0, 1), (0, 1, 0), (0, 0, 0)):
        # A flagged identity matrix must produce the same style as an
        # unflagged matrix normalized to identity by the stock code.
        reference = expected[3] if (slot, mono) == (0, 0) else baseline(base, slot, mono, custom)
        assert payload(capture(camera, call, slot, mono, custom)) == payload(reference), (slot, mono, custom)
    verify_grain(camera, call)
    verify_capture_callers(base, entries)
    report = dict(passed=True, captures=len(rows)+4, changes=rows, synthetic_grain_rows_passed=True,
                  native_caller_captures=10,
                  scope='Native color pipeline and both caller paths using mapped emulator state',
                  camera_hardware_validated=False, jpeg_grain_integrated=False)
    (STYLE_DATA / 'switch-verification.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'{report["captures"]} consecutive native color payloads matched byte-for-byte')
    print('10 captures through both native caller paths preserved the original matrix and matched the selected tone curve')
    print('Synthetic grain verified in all four styles with independent On and Off')


if __name__ == '__main__':
    main()
