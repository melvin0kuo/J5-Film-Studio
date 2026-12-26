#!/usr/bin/env python3
"""Exercise the J5 Picture Control editor's native setter and getter offline."""
import struct
import sys
from pathlib import Path

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R3

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze import ROOT
from style_switch_model import RUNTIME_DELTA, open_camera

SUCCESS = 0xf0000000
PC_FACTORY = 0x80b550f8
PC_DATA = 0x80bd1c08
PROPERTY_SERVICE = 0x40028000
READBACK = 0x40026000
PROBE = 0x40029000
SAVE = 0x40029010
LOAD = 0x40029020

# Slider indices in the native Standard editor, in the order of properties
# 0xc1 through 0xc5 (sharpening, contrast, brightness, saturation, hue).
# Manual adjustment leaves quick adjust at its native 0xff sentinel.
RECIPES = {
    'FuJi Soft': (3, 2, 2, 2, 3),
    'Leica Vivid': (6, 6, 1, 7, 3),
    'Kodak Warm': (4, 3, 1, 3, 2),
}


def verify():
    image = (ROOT / 'J5_0101.decoded.bin').read_bytes()
    camera, call = open_camera(image, (b'', {}), packaged=True, decoded_image=image)

    def words(address, *values):
        camera.mem_write(address, struct.pack(f'<{len(values)}I', *values))

    # Use the actual firmware vtables and Standard profile. Replace the OS
    # logging, mutex and storage callbacks with synchronous in-memory services.
    words(0x8092e994, PC_FACTORY)
    words(PC_FACTORY, 0x1606d64)
    words(PC_FACTORY + 4 + 0x58, PROPERTY_SERVICE)
    words(PROPERTY_SERVICE, PROPERTY_SERVICE + 16)
    words(PROPERTY_SERVICE + 16, PROBE | 1, 0, SAVE | 1, LOAD | 1)
    words(0x80ce9954, 0x1616288)
    words(0x80bd1af8 + 0x50, 0x80920f00)
    native_data = 0x16c5cc0 - RUNTIME_DELTA + (0x80920f00 - 0x808248e0)
    camera.mem_write(0x80920f00, image[native_data:native_data + 0x358])
    words(PC_DATA + 0x64, 1)

    save_calls = []

    def return_from_platform(cpu, address, _size, _context):
        if address == PROBE:
            words(cpu.reg_read(UC_ARM_REG_R3), 1)
        elif address == SAVE:
            save_calls.append(address)
        cpu.reg_write(UC_ARM_REG_R0, SUCCESS)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for where in (0x311a20 + RUNTIME_DELTA, 0x311c10 + RUNTIME_DELTA,
                  0x311c18 + RUNTIME_DELTA, PROBE, SAVE, LOAD):
        camera.hook_add(UC_HOOK_CODE, return_from_platform, begin=where, end=where)

    def apply(record):
        registers = struct.unpack('<III', record + b'\0')
        return call(0x348e8e, 0, 0, 0, registers[0], stack_args=registers[1:])

    def read_record():
        assert call(0x348e5c, 0, 0, 0, READBACK) == SUCCESS
        return bytes(camera.mem_read(READBACK, 11))

    # Give Original a non-default contrast to check restoration of an
    # existing adjustment. The presets operate on a copy of its record.
    original = bytes((0, 0, 255, 131, 129, 128, 128, 128, 128, 128, 132))
    assert apply(original) == SUCCESS
    assert read_record()[2:] == original[2:]
    previous = original
    for name, sliders in RECIPES.items():
        record = bytearray(original)
        for index, slider in enumerate(sliders, start=1):
            call(0x3b69e2, 0, 0xc0 + index, slider, READBACK)
            value, = struct.unpack('<I', camera.mem_read(READBACK, 4))
            record[2 + index] = value
        assert apply(record) == SUCCESS, name
        assert read_record()[2:] == record[2:], name
        assert record != previous, name
        previous = record
        print(name, 'native fields:', *record[2:8])

    bad = bytearray(previous)
    bad[6] = 132  # Above the native maximum for Standard saturation.
    assert apply(bad) != SUCCESS
    assert read_record()[2:] == previous[2:]
    assert apply(original) == SUCCESS
    assert read_record()[2:] == original[2:]
    assert len(save_calls) == len(RECIPES) + 2
    print('Validated three native records, rejection of invalid saturation, and restoration.')


if __name__ == '__main__':
    verify()
