"""Map the runtime switch into an emulator. No update container is created."""
import struct
import subprocess
import tempfile
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
)
from build_style_tables import OUT, SIZE, STYLES
from verify_pipeline import STOP

RUNTIME_DELTA = 0x7ffb0
STACK = 0x400f0000
HELPER = 0x400a0000
TABLES = 0x40060000
PACKAGE_CODE_OFFSET = 0x367b1c
PACKAGE_CODE_END = 0x368400
PACKAGE_ALLOC = 0x3300 + 3*SIZE
FOLDER = Path(__file__).resolve().parent


def entry_points(*, packaged=False):
    with tempfile.TemporaryDirectory() as folder:
        obj = Path(folder) / 'style_switch.o'
        source = (FOLDER/'style_switch.s').read_text()
        if packaged:
            source = '.set PACKAGE_LAYOUT, 1\n' + source
        subprocess.run(
            ['clang', '--target=armv5te-none-eabi', '-x', 'assembler', '-c', '-', '-o', str(obj)],
            cwd=FOLDER, input=source, text=True, check=True,
        )
        blob = obj.read_bytes()
    if blob[:6] != b'\x7fELF\x01\x01':
        raise ValueError('Expected little-endian ELF32')
    offset = struct.unpack_from('<I', blob, 32)[0]
    length, count, names = struct.unpack_from('<HHH', blob, 46)
    sections = [struct.unpack_from('<10I', blob, offset + length*i) for i in range(count)]

    def contents(index):
        section = sections[index]
        return blob[section[4]:section[4] + section[5]]

    def name_at(strings, start):
        return strings[start:strings.index(b'\0', start)].decode()

    if any(section[1] in (4, 9) and section[5] for section in sections):
        raise ValueError('Unresolved assembly relocation')
    text_index = next(i for i, s in enumerate(sections) if name_at(contents(names), s[0]) == '.text')
    symtab_index = next(i for i, s in enumerate(sections) if s[1] == 2)
    strings = contents(sections[symtab_index][6])
    addresses = {}
    image_address = PACKAGE_CODE_OFFSET+RUNTIME_DELTA if packaged else HELPER
    for name, value, _, info, _, section in struct.iter_unpack('<IIIBBH', contents(symtab_index)):
        if section == text_index and info in (0x11, 0x12):
            addresses[name_at(strings, name)] = image_address + (value & ~1)
    return contents(text_index), addresses


def thumb_bl(site, target):
    delta = target - (site + 4)
    if delta % 2 or not -0x400000 <= delta < 0x400000:
        raise ValueError('Hook target out of range')
    return struct.pack('<HH', 0xf000 | ((delta >> 12) & 0x7ff), 0xf800 | ((delta >> 1) & 0x7ff))


def patch_image(base, entries, *, menu=False, packaged=False):
    code, addresses = entries
    image = bytearray(base[0x50:])
    hooks = (
        (0x51cfc, b'\x28\x68\x3a\x00', 0x367558, 'apply_film_controls'),
        (0x1b4be, b'\x08\x68\xe0\x60', 0x367564, 'invalidate_curves'),
    )
    if menu:
        allocation = 0x9f790-0x50
        if image[allocation:allocation+4] != struct.pack('<I', 0x2efa):
            raise ValueError('Unexpected upstream menu allocation')
        struct.pack_into('<I', image, allocation, PACKAGE_ALLOC if packaged else 0x3300)
        ui_property_limit = 0x277468-0x50
        if image[ui_property_limit:ui_property_limit+4] != struct.pack('<I', 0x445):
            raise ValueError('Unexpected upstream menu property bound')
        struct.pack_into('<I', image, ui_property_limit, 0x448)
        for site in (0x9fa94, 0x9fc3a, 0x9fc72, 0x9fca8):
            if image[site-0x50] != 10:
                raise ValueError(f'Unexpected caption dispatch at {site:#x}')
            image[site-0x50] = 18
        # A spare native factory slot gives Film its own return-selection
        # identity, while constructing the same four-row Display class.
        factory_entry = 0x4aabb0-0x50
        if image[factory_entry:factory_entry+4] != bytes.fromhex('44070000'):
            raise ValueError('Film factory slot no longer has its original empty entry')
        struct.pack_into('<I', image, factory_entry, 0x388)
        for offset, old, symbol in (
            (0x159de04, 0x2f76c9, 'film_ok'),
            (0x159de10, 0x2f78a7, 'film_touch'),
        ):
            start = offset-0x50
            if image[start:start+4] != struct.pack('<I', old):
                raise ValueError(f'Unexpected choice callback at {offset:#x}')
            struct.pack_into('<I', image, start, addresses[symbol] | 1)
        hooks += (
            (0x9f780, bytes.fromhex('0e990160'), 0x367570, 'extend_menu'),
            (0x9fed2, bytes.fromhex('fff75dfd'), 0x36757c, 'menu_get'),
            (0x8fc3a, bytes.fromhex('0ff0d7fd'), 0x367588, 'menu_set'),
            (0x9fa9a, bytes.fromhex('00f017f8'), 0x367594, 'caption_text'),
            (0x9fc42, bytes.fromhex('fff73bfe'), 0x3675a0, 'caption_meta'),
            (0x9fc7a, bytes.fromhex('fff71ffe'), 0x3675a0, 'caption_meta'),
            (0x9fcb0, bytes.fromhex('fff704fe'), 0x3675a0, 'caption_meta'),
            (0x39b852, bytes.fromhex('64f493fd'), 0x3675b8, 'bind_film_display'),
            (0x3370cc, bytes.fromhex('68f5eefe'), 0x3675c4, 'film_title'),
            (0x277006, bytes.fromhex('cef0cdfa'), 0x3675d0, 'ui_film_read'),
            (0x2770b0, bytes.fromhex('cef078fa'), 0x3675d0, 'ui_film_read'),
        )
    for site, original, trampoline, symbol in hooks:
        if image[site-0x50:site-0x4c] != original:
            raise ValueError(f'Unexpected original code at {site:#x}')
        image[site-0x50:site-0x4c] = thumb_bl(site, trampoline)
        # push r3, ldr r3,[pc,#4], bx r3, nop, address.
        thunk = struct.pack('<HHHHI', 0xb408, 0x4b01, 0x4718, 0x46c0, addresses[symbol] | 1)
        image[trampoline-0x50:trampoline-0x50+len(thunk)] = thunk
    image[0x367552-0x50:0x367554-0x50] = b'\x70\x47'
    if packaged:
        end = PACKAGE_CODE_OFFSET+len(code)
        if end > PACKAGE_CODE_END:
            raise ValueError(f'Code leaves the retired diagnostic range: {end:#x}')
        if min(addresses.values()) < PACKAGE_CODE_OFFSET+RUNTIME_DELTA:
            raise ValueError('Package hooks must point inside the native image')
        image[PACKAGE_CODE_OFFSET-0x50:end-0x50] = code
    return base[:0x50]+bytes(image)


def open_camera(base, entries, *, menu=False, packaged=False, decoded_image=None):
    code, addresses = entries
    if decoded_image is None:
        decoded_image = patch_image(base, entries, menu=menu, packaged=packaged)
    image = decoded_image[0x50:]
    camera = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    length = (len(image) + 4095) & ~4095
    camera.mem_map(0x80000, length)
    camera.mem_write(0x80000, bytes(image))
    camera.mem_protect(0x80000, length, UC_PROT_READ | UC_PROT_EXEC)
    camera.mem_map(0x80000000, 0x2000000)
    camera.mem_map(0x40000000, 0x100000)
    if not packaged:
        camera.mem_write(HELPER, code)
        camera.mem_protect(HELPER, 0x1000, UC_PROT_READ | UC_PROT_EXEC)
        camera.mem_write(0x400e0008, struct.pack('<3I', TABLES, TABLES+0x5000, TABLES+0xa000))
        for index, name in enumerate(tuple(STYLES)[1:]):
            data = (OUT / f'{name}.native-table.dat').read_bytes()
            if len(data) != SIZE:
                raise ValueError(f'Wrong table size for {name}')
            camera.mem_write(TABLES + index * 0x5000, data)
        camera.mem_protect(TABLES, 0xf000, UC_PROT_READ)

    def call(entry, *args, stack_args=(), max_instructions=2_000_000):
        address = addresses[entry] if isinstance(entry, str) else entry + RUNTIME_DELTA
        for register, value in zip(
            (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3),
            args + (0,) * (4-len(args)),
        ):
            camera.reg_write(register, value)
        camera.reg_write(UC_ARM_REG_SP, STACK)
        if stack_args:
            camera.mem_write(STACK, struct.pack(f'<{len(stack_args)}I', *stack_args))
        camera.reg_write(UC_ARM_REG_LR, STOP | 1)
        camera.emu_start(address | 1, STOP, count=max_instructions)
        if camera.reg_read(UC_ARM_REG_PC) != STOP or camera.reg_read(UC_ARM_REG_SP) != STACK:
            raise AssertionError(f'Invalid native return from {entry}')
        return camera.reg_read(UC_ARM_REG_R0)

    return camera, call
