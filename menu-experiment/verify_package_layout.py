#!/usr/bin/env python3
"""Verify that the film extension can run from only image bytes and native heap."""
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_style_tables import CURVES, OUT, SIZE, STYLES, TONE_KNOTS, curve
from package_validation import roundtrip
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_PC, UC_ARM_REG_LR
from style_switch_model import RUNTIME_DELTA, open_camera
from verify_menu_layout import (
    HEAP, ROOT_SLOT, ROM_MENU, SUCCESS, INVALID, constructor, read, write, enumerate_rows,
    verify_display_path, verify_ui_setting_roundtrip,
)
from verify_pipeline import AUX, OUT as YUV_PARAMS, P, PAIR, PTR

ALLOCATED = 0x3300 + 3*SIZE
NATIVE_TABLE = 0x15a0df0
CURRENT_STATE = 0x40027000
NATIVE_MATRIX = (15200, 512, 672, -420, 16684, 120, 700, -200, 15884)
IDENTITY_MATRIX = (16384, 0, 0, 0, 16384, 0, 0, 0, 16384)
PICTURE_CONTROLS = {
    1: (128, 128, 128, 128),
    2: (129, 128, 129, 128),
    3: (128, 128, 129, 128),
}
WHITE_BALANCE_SHIFTS = {1: (1, 2), 2: (0, 0), 3: (-2, 0)}


def expected_native_parameters(source, style):
    params = bytearray(source)
    is_standard = struct.unpack_from('<I', source, 0x2c)[0] == NATIVE_TABLE
    if style and is_standard and not params[0x20]:
        params[0x23:0x27] = bytes(PICTURE_CONTROLS[style])
        if params[0x14] <= 6:
            for offset, delta in zip((0x1c, 0x1d), WHITE_BALANCE_SHIFTS[style]):
                adjustment, = struct.unpack_from('<b', source, offset)
                if -6 <= adjustment <= 6:
                    struct.pack_into('<b', params, offset, max(-6, min(6, adjustment + delta)))
    return bytes(params)


def write_native_matrix(camera, call, matrix):
    capture = 0x40030000
    calibration = 0x40031000
    write(camera, capture+0x250, '<I', calibration)
    write(camera, calibration+0x195f8, '<H9h', 1, *matrix)
    call(0x31f02c, 0, 1, capture, 0, stack_args=(CURRENT_STATE+0x268,))
    assert read(camera, CURRENT_STATE+0x268, '<Bx9h') == (1, *matrix)


def verify_capture_status(camera, call, stage):
    title = f'Film10 D{stage}'
    pointer = call(0x367594, 0x3b6)
    actual = bytes(camera.mem_read(pointer, 2*(len(title)+1))).decode('utf-16le').split('\0')[0]
    assert actual == title, ('Film capture status', actual, title)
    assert call(0x3675a0, 0x3b6) == len(title) << 10


def expected_curves(stock_table, name):
    updated = bytearray(stock_table)
    anchors = [0, 2048, 4096, 6144]
    assert curve(anchors, name) == list(TONE_KNOTS[name][:4])
    for start in CURVES:
        source = struct.unpack_from('<2048H', stock_table, start)
        result = curve(source, name)
        assert all(x <= y for x, y in zip(result, result[1:])) and 0 <= result[0] <= result[-1] <= 8190
        struct.pack_into('<2048H', updated, start, *result)
    return updated


def verify_alternate_color_entries(base, camera, call, params, prop_in):
    # Exercise the three stock stage-one entries followed by the same
    # stage-two entry with each request's auxiliary buffer address.
    stock, stock_call = open_camera(base, (b'', {}), packaged=True, decoded_image=base)
    outputs = (YUV_PARAMS, YUV_PARAMS+0x1000, YUV_PARAMS+0x2000, YUV_PARAMS+0x3000)
    write(stock, PTR, '<IIII', *outputs)
    original = bytes(params)
    calibrated = bytearray(params)
    calibrated[0] = 1
    struct.pack_into('<9h', calibrated, 2, *NATIVE_MATRIX)
    struct.pack_into('<b', calibrated, 0x1c, -5)
    preset_wb = bytearray(params)
    preset_wb[0x14] = 8
    limited_wb = bytearray(params)
    struct.pack_into('<bb', limited_wb, 0x1c, 6, 5)
    invalid_wb_axis = bytearray(params)
    struct.pack_into('<bb', invalid_wb_axis, 0x1c, -3, -7)
    mono = bytearray(params)
    mono[0x20] = 1
    other_profile = bytearray(params)
    struct.pack_into('<I', other_profile, 0x2c, NATIVE_TABLE + SIZE)
    cases = [(1, original, 4), (2, original, 4), (3, original, 4), (0, original, 0),
             (3, calibrated, 4), (3, preset_wb, 4), (3, mono, 0), (3, other_profile, 0),
             (1, preset_wb, 4), (1, limited_wb, 4), (1, invalid_wb_axis, 4),
             (1, mono, 0), (1, other_profile, 0)]
    for entry in (0xe204, 0xe24e, 0xe298):
        for style, source, stage in cases:
            write(camera, prop_in, '<I', style)
            assert call(0x367588, 0, 0x445, prop_in) == SUCCESS
            camera.mem_write(YUV_PARAMS, bytes(0x3000))
            stock.mem_write(YUV_PARAMS, bytes(0x3000))
            camera.mem_write(P, bytes(source))
            stock.mem_write(P, expected_native_parameters(source, style))
            call(entry, P, AUX, PTR)
            stock_call(entry, P, AUX, PTR)
            assert camera.mem_read(YUV_PARAMS, 0x3000) == stock.mem_read(YUV_PARAMS, 0x3000), (
                'Alternate color entry output differs from native Picture Control', entry, style, stage
            )
            assert bytes(camera.mem_read(P, len(source))) == source
            verify_capture_status(camera, call, stage)
            table, = struct.unpack_from('<I', source, 0x2c)
            write(camera, PAIR, '<II', table, YUV_PARAMS+0x11ec)
            call(0xe2ea, PAIR, PTR+12)
            effective_table = HEAP+0x3300+SIZE*(style-1) if stage else table
            assert bytes(camera.mem_read(YUV_PARAMS+0x30d2, 4096)) == bytes(
                camera.mem_read(effective_table+0x2336, 4096)
            ), ('Wrong tone curve', entry, style, stage)
            assert read(camera, PAIR, '<II') == (table, YUV_PARAMS+0x11ec)
            verify_capture_status(camera, call, 5 if stage else 0)
    return len(cases)*3


def verify_curve_handoff(camera, call, params, prop_in):
    first = YUV_PARAMS+0x1000
    second = 0x40052000
    collision = 0x40055000

    def prepare(buffer, style):
        write(camera, prop_in, '<I', style)
        assert call(0x367588, 0, 0x445, prop_in) == SUCCESS
        write(camera, PTR+4, '<I', buffer)
        camera.mem_write(P, bytes(params))
        call(0xe204, P, AUX, PTR)

    def verify_curve(buffer, style):
        write(camera, PAIR, '<II', NATIVE_TABLE, buffer+0x1ec)
        call(0xe2ea, PAIR, PTR+12)
        expected = HEAP+0x3300+SIZE*(style-1) if style else NATIVE_TABLE
        assert bytes(camera.mem_read(YUV_PARAMS+0x30d2, 4096)) == bytes(
            camera.mem_read(expected+0x2336, 4096)
        )

    prepare(first, 1)
    prepare(second, 2)
    verify_curve(first, 1)
    verify_curve(second, 2)
    prepare(collision, 3)
    verify_curve(first, 0)  # A displaced descriptor gets the stock curve.
    verify_curve(collision, 3)


def verify(base, entries, decoded, *, heap_size=ALLOCATED, model_absent_sd=False):
    camera, call = open_camera(base, entries, menu=True, packaged=True, decoded_image=decoded)
    if model_absent_sd:
        # This fixture models Picture Control and menus only. File I/O is covered by
        # the card integration tests. Nikon FileOpen returns this on an unavailable device.
        def no_card(cpu, _address, _size, _ctx):
            cpu.reg_write(UC_ARM_REG_R0, 0xf0000009)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
        address = 0x2808 + RUNTIME_DELTA
        camera.hook_add(UC_HOOK_CODE, no_card, begin=address, end=address)
    write(camera, ROOT_SLOT, '<I', ROM_MENU)
    prop_in, prop_out = 0x40026000, 0x40026004
    # A new setting cannot be changed until the native heap is ready.
    write(camera, prop_in, '<I', 3)
    assert call(0x367588, 0, 0x445, prop_in) == INVALID, 'Changed a setting before initialization'
    assert call(0x36757c, 0, 0x445, 4, prop_out) == SUCCESS
    assert read(camera, prop_out, '<I') == (0,)
    assert call('select_table', NATIVE_TABLE, 0, 0) == NATIVE_TABLE
    # Force allocation failure. The native constructor must retain the
    # bound stock menu and leave the selector in its preinitialization state.
    write(camera, 0x8082edb8, '<II', 0xe3a00000, 0xe12fff1e)
    call(0x9f534)
    assert read(camera, ROOT_SLOT, '<I') == (ROM_MENU,)
    assert call('select_table', NATIVE_TABLE, 0, 0) == NATIVE_TABLE

    camera.mem_write(HEAP+0x3200, b'\xff'*0x100)
    constructor(camera, call, heap_size, canary_size=heap_size)
    assert call('get_style') == 0 and call('get_grain') == 0
    verify_capture_status(camera, call, 0)
    # Display's object constructor backs exactly four rows. Setup has
    # 21 slots, so put a two-row Film page in its twentieth slot.
    assert [node for node, _ in enumerate_rows(camera, call, 329)] == [325, 326, 327, 328], 'Existing Custom page exceeds native capacity'
    assert enumerate_rows(camera, call, 3)[-2:][0][0] == 329
    assert enumerate_rows(camera, call, 3)[-1][0] == 332
    assert len(enumerate_rows(camera, call, 3)) == 20
    assert len({value for _, value in enumerate_rows(camera, call, 3)}) == 20
    assert enumerate_rows(camera, call, 332) == [(330, 0), (331, 1)]
    verify_display_path(camera, call)
    verify_ui_setting_roundtrip(camera, call)
    stock_table = bytes(camera.mem_read(NATIVE_TABLE, SIZE))
    for index, name in enumerate(tuple(STYLES)[1:]):
        address = HEAP+0x3300+SIZE*index
        actual = bytes(camera.mem_read(address, SIZE))
        assert actual == expected_curves(stock_table, name), f'Incorrect heap table for {name}'
    assert bytes(camera.mem_read(HEAP+heap_size, 16)) == b'J5 MENU CANARY!!'
    write(camera, prop_in, '<I', 1)
    assert call(0x367588, 0, 0x446, prop_in) == SUCCESS
    assert call('get_grain') == 1
    call(0x9f534)
    assert read(camera, ROOT_SLOT, '<I') == (HEAP,) and call('get_grain') == 1

    # Upstream state must be usable through the actual color call site.
    manager = 0x809326e4
    write(camera, manager+0x3c, '<III', CURRENT_STATE, 0, 0x40028000)
    params = bytearray(0xa0)
    struct.pack_into('<H', params, 0x1e, 1)
    params[0x21:0x2a] = bytes([3, 3]+[128]*7)
    struct.pack_into('<I', params, 0x2c, NATIVE_TABLE)
    camera.mem_write(CURRENT_STATE+0x268, bytes(params))
    write(camera, PTR, '<IIII', YUV_PARAMS, YUV_PARAMS+0x1000, YUV_PARAMS+0x2000, YUV_PARAMS+0x3000)
    for native in (NATIVE_MATRIX, None):
        if native:
            write_native_matrix(camera, call, native)
        else:
            camera.mem_write(CURRENT_STATE+0x268, bytes(params))
        for style in (1, 2, 3, 0):
            write(camera, prop_in, '<I', style)
            assert call(0x367588, 0, 0x445, prop_in) == SUCCESS
            verify_capture_status(camera, call, 0)
            call(0x368596, PTR)
            verify_capture_status(camera, call, 5 if style else 0)
            expected_table = HEAP+0x3300+SIZE*(style-1) if style else NATIVE_TABLE
            assert read(camera, manager+0x48, '<I') == (NATIVE_TABLE,)
            matrix = struct.pack('<9h', *(native if native else IDENTITY_MATRIX))
            if native:
                assert read(camera, CURRENT_STATE+0x268, '<Bx9h') == (1, *native)
            assert bytes(camera.mem_read(YUV_PARAMS+0x1080, len(matrix))) == matrix, (style, native)
            assert bytes(camera.mem_read(YUV_PARAMS+0x30d2, 4096)) == bytes(camera.mem_read(expected_table+0x2336,4096))
            assert call('get_grain') == 1
    alternate_captures = verify_alternate_color_entries(base, camera, call, params, prop_in)
    verify_curve_handoff(camera, call, params, prop_in)
    write(camera, prop_in, '<I', 0)
    assert call(0x367588, 0, 0x446, prop_in) == SUCCESS
    assert call('get_grain') == 0
    return 8 + alternate_captures


if __name__ == '__main__':
    base, entries, decoded, report = roundtrip()
    report['style_captures_passed'] = verify(base, entries, decoded)
    (OUT/'package-layout-verification.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))
