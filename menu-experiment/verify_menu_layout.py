#!/usr/bin/env python3
"""Run XCQi's menu constructor and native node readers in an isolated model."""
import json
import struct
import sys
from pathlib import Path
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze import ROOT, transform
from build_style_tables import OUT
from style_switch_model import RUNTIME_DELTA, entry_points, open_camera

ROOT_SLOT = 0x8092e988
ROM_MENU = 0xfe6fe4
HEAP = 0x40010000
HEAP_SIZE = 0x3300
NODE_SIZE = 0x18
ROW_SIZE = 0xc
PAGE_ID = 329
TEST_NODE = 0x4002a000
STYLE_ID = 330
GRAIN_ID = 331
FILM_ID = 332
STYLE_KEY = 0x445
GRAIN_KEY = 0x446
SUCCESS = 0xf0000000
INVALID = SUCCESS + 2
CAPTIONS = {
    0x3b0: 'Film style', 0x3b1: 'Grain', 0x3b2: 'Original',
    0x3b3: 'FuJi Soft', 0x3b4: 'Leica Vivid', 0x3b5: 'Kodak Warm', 0x3b6: 'Film',
}


def read(camera, address, fmt):
    return struct.unpack(fmt, camera.mem_read(address, struct.calcsize(fmt)))


def write(camera, address, fmt, *values):
    camera.mem_write(address, struct.pack(fmt, *values))


def constructor(camera, call, expected_size, *, canary_size=HEAP_SIZE):
    write(camera, ROOT_SLOT, '<I', ROM_MENU)
    # ARM fixture for only the RTOS allocator. All menu cloning and text
    # decoding instructions remain native.
    write(camera, 0x8082edb8, '<IIII', 0xe59f100c, 0xe5810000, 0xe59f0000, 0xe12fff1e)
    write(camera, 0x8082edc8, '<II', HEAP, HEAP-4)
    camera.ctl_remove_cache(0x8082edb8, 0x8082edd0)
    camera.mem_write(HEAP+canary_size, b'J5 MENU CANARY!!')
    call(0x9f534)
    assert read(camera, ROOT_SLOT, '<I') == (HEAP,)
    assert read(camera, HEAP-4, '<I') == (expected_size,)


def enumerate_rows(camera, call, node):
    record = HEAP + NODE_SIZE * node
    count, = read(camera, record+0x11, '<B')
    write(camera, TEST_NODE, '<H', node)
    return [
        (
            call(0x52fd40, TEST_NODE, position),
            call(0x52fd5c, TEST_NODE, position),
        )
        for position in range(count)
    ]


def verify_display_path(camera, call):
    """Exercise native Display initialization, list traversal and slot admission."""
    obj = 0x40030000
    custom_instance = call(0x4aaa80, 0x24, 3)
    film_instance = call(0x4aaa80, 0x2e, 4)
    assert custom_instance and film_instance and custom_instance != film_instance
    assert call(0x4ab240, 0x24) == custom_instance
    assert call(0x4ab240, 0x2e) == film_instance
    initializer = 0x276d44 + RUNTIME_DELTA
    property_reader = 0x27708e + RUNTIME_DELTA
    accepted = 0x278b22 + RUNTIME_DELTA
    skipped = 0x278c20 + RUNTIME_DELTA
    draw_return = 0x278a96 + RUNTIME_DELTA
    initialized = []
    rows = []
    rejected = []

    def hook(cpu, address, _size, _context):
        if address == initializer:
            page = cpu.reg_read(UC_ARM_REG_R0)
            assert page == obj
            count = cpu.reg_read(UC_ARM_REG_R2)
            initialized.append((read(cpu, page, '<I')[0], count))
            # Short circuit the platform widgets after recording the actual
            # pointer/count passed to the shared native initializer.
            write(cpu, page+0x1d0, '<H', count)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
        elif address == property_reader:
            # The property service is covered separately. This isolates LCD
            # row construction from RTOS property infrastructure.
            cpu.reg_write(UC_ARM_REG_R0, 1)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
        elif address == accepted:
            rows.append((cpu.reg_read(UC_ARM_REG_R2), cpu.reg_read(UC_ARM_REG_R1)))
            cpu.reg_write(UC_ARM_REG_PC, draw_return | 1)
        elif address == skipped:
            rejected.append(cpu.reg_read(UC_ARM_REG_R2))

    hooks = [camera.hook_add(UC_HOOK_CODE, hook, begin=a, end=a)
             for a in (initializer, property_reader, accepted, skipped)]
    try:
        for node, expected in ((PAGE_ID, 4), (FILM_ID, 2)):
            camera.mem_write(obj, bytes(0x1000))
            write(camera, obj, '<I', 0x1616b14)
            write(camera, obj+0x38, '<H', node)
            call(0x39b798, obj)
            assert initialized[-1] == (HEAP+0x229c, 4), (node, initialized)
            rows.clear()
            rejected.clear()
            call(0x370b6e, obj)
            assert [i for i, _ in rows] == list(range(expected)), (node, rows)
            assert not rejected, (node, rejected)
            if node == FILM_ID:
                assert [caption for _, caption in rows] == [0x3b7, 0x3b1], rows
    finally:
        for handle in hooks:
            camera.hook_del(handle)
    title_object = obj+0xc00
    write(camera, title_object+0x34, '<I', obj)
    for node, caption in ((FILM_ID, 0x3b6), (STYLE_ID, 0x3b0), (GRAIN_ID, 0x3b1), (PAGE_ID, 0x3af)):
        write(camera, obj+0x38, '<H', node)
        camera.reg_write(UC_ARM_REG_R4, title_object)
        assert call(0x3675c4, title_object) == title_object
        assert camera.reg_read(UC_ARM_REG_R1) == caption, node


def verify_ui_setting_roundtrip(camera, call):
    """Use the real confirmed-choice handler and the real parent UI read."""
    obj, values, prop, ui = 0x40032000, 0x40036000, 0x40036600, 0x40036700
    # The UI property wrapper needs a UI singleton with a query method, and
    # the real property service needs an initialized vtable.
    write(camera, ui, '<I', ui+0x100)
    write(camera, ui+0x100+0x6c, '<I', ui+0x201)
    camera.mem_write(ui+0x200, bytes.fromhex('7047'))
    write(camera, 0x80ce555c, '<I', 0x1600d00)
    write(camera, prop, '<I', 0x1600d00)
    write(camera, 0x8091eae8, '<I', prop)
    stubs = {
        0x34a130: ui,           # UI singleton
        0x311c10: SUCCESS,      # RTOS property lock
        0x311c18: SUCCESS,      # RTOS property unlock
        0xa28ce: SUCCESS,       # RTOS property notifications
        0x2770ca: 0,            # Menu closure animation
    }

    def return_from_platform(cpu, address, _size, _context):
        cpu.reg_write(UC_ARM_REG_R0, stubs[address-RUNTIME_DELTA])
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    hooks = [
        camera.hook_add(UC_HOOK_CODE, return_from_platform, begin=p+RUNTIME_DELTA, end=p+RUNTIME_DELTA)
        for p in stubs
    ]
    try:
        write(camera, obj, '<I', 0x161dc90)
        write(camera, obj+0x278, '<I', values)
        for node, key in ((STYLE_ID, STYLE_KEY), (GRAIN_ID, GRAIN_KEY), (FILM_ID, 0x447)):
            write(camera, obj+0x38, '<H', node)
            assert call(0x370aee, obj, obj+0x27c, obj+0x22c) == 1
            assert read(camera, obj+0x27c, '<I') == (key,)
            for index, (_, value) in enumerate(enumerate_rows(camera, call, node)):
                write(camera, values+4*index, '<I', value)
                write(camera, obj+0x274, '<B', index)
                if node != FILM_ID:
                    widget = ui+0x300
                    write(camera, obj+0x44+4*index, '<I', widget)
                    for offset in (0x124, 0x130):
                        # Alternate the stored value before each callback so
                        # each entry must perform the change on its own.
                        other = (value+1) % (4 if node == STYLE_ID else 2)
                        write(camera, TEST_NODE+0x30, '<I', other)
                        assert call(0x367588, 0, key, TEST_NODE+0x30) == SUCCESS
                        callback = read(camera, 0x161dc90+offset, '<I')[0]
                        call((callback & ~1)-RUNTIME_DELTA, obj)
                        assert call(0x36757c, 0, key, 4, TEST_NODE+0x20) == SUCCESS
                        assert read(camera, TEST_NODE+0x20, '<I') == (value,), (node, value, offset)
                else:
                    call(0x2778f6, obj)
                saved = TEST_NODE+0x20
                assert call(0x36757c, 0, key, 4, saved) == SUCCESS
                assert read(camera, saved, '<I') == (value,), ('choice not saved', node, value)
                displayed = saved+4
                write(camera, displayed, '<I', 0xffffffff)
                assert call(0x27708e, obj, key, 4, displayed) == SUCCESS, ('parent read rejected', node, value)
                assert read(camera, displayed, '<I') == (value,), ('wrong parent value', node, value)
                if node in (STYLE_ID, GRAIN_ID):
                    write(camera, TEST_NODE, '<H', node)
                    summary = call(0x52fdb8, TEST_NODE, index)
                    captions = (0xffff,)*4 if node == STYLE_ID else (0x1ed,0x1ee)
                    assert summary == captions[value], ('wrong parent caption', node, value, summary)
                    if node == STYLE_ID:
                        label = 'Style: ' + CAPTIONS[0x3b2+value]
                        write(camera, TEST_NODE, '<H', 0x3b7)
                        assert call(0x52fe90, TEST_NODE) == len(label)
                        pointer = call(0x367594, 0x3b7)
                        expected = label.encode('utf-16le') + b'\0\0'
                        assert bytes(camera.mem_read(pointer, len(expected))) == expected
        assert call(0x27708e, obj, 0x448, 4, TEST_NODE+0x24) == 0
        # Back remains the native cancel callback and must not save the
        # current highlighted row.
        write(camera, obj+0x38, '<H', STYLE_ID)
        write(camera, obj+0x274, '<B', 0)
        back = read(camera, 0x161dc90+0x128, '<I')[0]
        call((back & ~1)-RUNTIME_DELTA, obj)
        assert call('get_style') == 3
    finally:
        for handle in hooks:
            camera.hook_del(handle)


def main():
    base = transform((ROOT / 'upstream/J5_0101_patched_v11.1.bin').read_bytes())
    camera, call = open_camera(base, entry_points())
    constructor(camera, call, 0x2efa)
    previous = enumerate_rows(camera, call, PAGE_ID)
    assert [node for node, _ in previous] == [325, 326, 327, 328]
    native_setup, = read(camera, HEAP+0x5c, '<I')
    setup_bytes = bytes(camera.mem_read(native_setup, 19*ROW_SIZE))
    original_text = bytes(camera.mem_read(HEAP+0x24d4, 0x2efa-0x24d4))
    camera, call = open_camera(base, entry_points(), menu=True)
    constructor(camera, call, HEAP_SIZE)
    assert enumerate_rows(camera, call, PAGE_ID) == previous
    assert len(enumerate_rows(camera, call, 3)) == 20
    assert enumerate_rows(camera, call, 3)[-1][0] == FILM_ID
    assert enumerate_rows(camera, call, FILM_ID) == [(STYLE_ID, 0), (GRAIN_ID, 1)]
    assert enumerate_rows(camera, call, 3)[-2:] == [(PAGE_ID, 0x24), (FILM_ID, 0x2e)]
    assert read(camera, HEAP+FILM_ID*NODE_SIZE+4, '<H') == (0x2e,)
    assert read(camera, 0x4aabb0+RUNTIME_DELTA, '<I') == read(camera, 0x4aab88+RUNTIME_DELTA, '<I')
    verify_ui_setting_roundtrip(camera, call)
    assert len({value for _, value in enumerate_rows(camera, call, 3)}) == 20
    relocated_setup, = read(camera, HEAP+0x5c, '<I')
    assert bytes(camera.mem_read(relocated_setup, len(setup_bytes))) == setup_bytes
    assert bytes(camera.mem_read(HEAP+0x24d4, len(original_text))) == original_text
    assert bytes(camera.mem_read(HEAP+HEAP_SIZE, 16)) == b'J5 MENU CANARY!!'
    for node, key, options in ((STYLE_ID, STYLE_KEY, (0, 1, 2, 3)), (GRAIN_ID, GRAIN_KEY, (1, 0))):
        assert call(0x370a06, node) == 4, 'Native parent chain not intact'
        write(camera, TEST_NODE, '<H', node)
        assert call(0x52fd94, TEST_NODE, TEST_NODE + 4) == key
        rows = enumerate_rows(camera, call, node)
        assert tuple(value for _, value in rows) == options
        for option in options:
            write(camera, TEST_NODE+8, '<I', option)
            assert call(0x367588, 0, key, TEST_NODE+8) == SUCCESS
            assert call(0x36757c, 0, key, 4, TEST_NODE+12) == SUCCESS
            assert read(camera, TEST_NODE+12, '<I') == (option,)
        write(camera, TEST_NODE+8, '<I', max(options)+1)
        assert call(0x367588, 0, key, TEST_NODE+8) == INVALID
        assert call(0x36757c, 0, key, 3, TEST_NODE+12) == INVALID
    assert call('get_style') == 3 and call('get_grain') == 0
    # The firmware's own style and length paths must recognize each caption.
    for caption_id, caption in CAPTIONS.items():
        write(camera, TEST_NODE, '<H', caption_id)
        assert call(0x52fe90, TEST_NODE) == len(caption)
        assert call(0x52fe68, TEST_NODE) == 0
        pointer = call(0x367594, caption_id)
        expected = caption.encode('utf-16le') + b'\0\0'
        assert bytes(camera.mem_read(pointer, len(expected))) == expected
    # Legacy properties still go through the upstream getter/setter.
    write(camera, TEST_NODE+8, '<I', 1)
    assert call(0x367588, 0, 0x442, TEST_NODE+8) == SUCCESS
    assert call(0x36757c, 0, 0x442, 4, TEST_NODE+12) == SUCCESS
    assert read(camera, TEST_NODE+12, '<I') == (1,)
    assert call('get_style') == 3 and call('get_grain') == 0
    write(camera, TEST_NODE+8, '<I', 1)
    assert call(0x367588, 0, 0x447, TEST_NODE+8) == SUCCESS
    assert call(0x36757c, 0, 0x447, 4, TEST_NODE+12) == SUCCESS
    assert read(camera, TEST_NODE+12, '<I') == (1,)
    assert call(0x36757c, 0, 0x444, 4, TEST_NODE+12) == SUCCESS
    assert read(camera, TEST_NODE+12, '<I') == (0,)
    verify_display_path(camera, call)
    report = dict(passed=True, setup_rows_preserved=19, customized_page_rows=4, film_page_rows=2,
                  option_values_verified=6, caption_ids=CAPTIONS,
                  native_ui_read_and_commit_verified=True, setup_values_distinct=True,
                  scope='Native list and row admission, with lower LCD and property services isolated',
                  on_camera_rendering_verified=False)
    (OUT / 'menu-layout-verification.json').write_text(json.dumps(report, indent=2)+'\n')
    print('The native Display page admitted all four Custom rows and both Film rows')


if __name__ == '__main__':
    main()
