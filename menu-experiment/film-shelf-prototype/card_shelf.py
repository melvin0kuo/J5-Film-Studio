#!/usr/bin/env python3
"""Build and verify the Nikon J5 M-Film panel, capture effects and SD settings."""
import argparse
import binascii
import hashlib
import json
import struct
import zipfile
from pathlib import Path

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R5, UC_ARM_REG_R7, UC_ARM_REG_SP,
)

from prototype import (
    ALLOCATED, FILM_DISPLAY_VTABLE, FILM_NODE, PANEL_DATE, PANEL_GRAIN,
    PANEL_TABS, PANEL_ROLL, RUNTIME_DELTA, SHELF_CARDS, TEMPLATE_HASH,
    HERE, compile_assembly, compile_lut_engine, compile_mfilm_ext, compile_quartz_date, compile_shelf, encode_geometry, shelf_geometry, verify,
)
from analyze import ROOT, inspect, transform
from style_switch_model import entry_points, thumb_bl
from verify_menu_layout import HEAP, read, write
from verify_package_layout import verify as verify_capture_package
from verify_cold_boot import verify_cold_boot

ASSET_PATH = Path("J5FILM/DATA/SHELF.BIN")
FILMS_PATH = Path("J5FILM/DATA/FILMS.BIN")
STATE_PATH = Path("J5FILM/STATE.BIN")

# Retired Awb::TResultBufferGain diagnostic routine (0x366b62 -> bx lr;
# keep 0x366b64..0x366c34 untouched for the preceding function's literal pool;
# 0x366c34..0x367552 = 2,334 bytes of pure Awb::TResultBufferGain strings/code).
AWB_DIAG_ENTRY = 0x366b62
PANEL_ARENA = 0x366c34
PANEL_ARENA_END = 0x367552

# Retired ImageCalc::TCameraInfo diagnostic routine (0x367552 already bx lr; 0x3675dc..0x367b1c = 1,344 bytes)
MFILM_ARENA = 0x3675dc
MFILM_ARENA_END = 0x367b1c

POSE_ARENA = 0x3683d8
POSE_ARENA_END = 0x3684a4

MOTION_ARENA = 0x368640
MOTION_ARENA_END = 0x3688a8

# 16 retired 52-byte ImageCalc debug format strings (0x%08X\r\n\0\0\0\0), 832 bytes.
QUARTZ_ARENA = 0x368f00
QUARTZ_ARENA_END = 0x369240

# 20 retired 52-byte ImageCalc debug format strings (0x%08X\r\n\0\0\0\0), 1,040 bytes.
LAB_ARENA = 0x369314
LAB_ARENA_END = 0x369724

# 18 retired ImageCalc debug format strings (0x%08X\r\n), 1,000 bytes.
REW_ARENA = 0x365204
REW_ARENA_END = 0x3655ec

# 19 retired ImageCalc debug format strings (0x%08X\r\n), 1,060 bytes.
LUT_ARENA = 0x3656bc
LUT_ARENA_END = 0x365ae0

# 19 retired ImageCalc debug format strings (0x%08X\r\n), 1,060 bytes.
HUD_ARENA = 0x365bbc
HUD_ARENA_END = 0x365fe0
SWAP_HUD_SITE = 0x13004a  # Real eglSwapBuffers pre-TranslateData (rt 0x001afffa: bl #0x1aff40)

DISPLAY_INIT_SLOT = 0x110
DISPLAY_REDRAW_SLOT = 0x108
DISPLAY_REFRESH_SLOT = 0x10c
SLIDE_DAMAGE_SITES = (0x331bce, 0x331cd6)
SLIDE_RUN_SITE = 0x331e34
TOUCH_HITTEST_SITE = 0x370704  # WindowManager::dispatchEvent hit-test (rt 0x003f06b4: add r1, sp, #8; blx r7)
IENUJPEG_VTABLE_ENCODE = 0x15cf584
IENUJPEG_STOCK_ENCODE = 0x00080d59
LIVEVIEW_CB1_SLOT = 0x31339c
LIVEVIEW_STOCK_CB1 = 0x00392c1f
FILM_CONTROLS_SITE = 0x51cfc
READY = int.from_bytes(b"J5OK", "little")

# Extended SD film recipes (styles 4..11 across Pages 2 & 3):
# 0x80-biased contrast/brightness/saturation/hue, signed ab/gm, mode (0=STD,1=MONO,2=VIVID,3=PORTRAIT,4=LANDSCAPE)
DEFAULT_PAGE2_RECIPES = (
    (0x80, 0x80, 0x80, 0x80, 0, 0, 0),    # 05 CineStill 800T: clean neutral NEF + M-Film 05.LUT YVYU 3D LUT
    (0x80, 0x80, 0x80, 0x80, 0, 0, 0),    # 06 Velvia 50: clean neutral NEF + M-Film 06.LUT (spektrafilm)
    (0x83, 0x80, 0x80, 0x80, 0, 0, 1),    # 07 Tri-X 400: native MONOCHROME table, punchy B&W
    (0x7f, 0x81, 0x80, 0x80, 0, 0, 1),    # 08 Ilford HP5: native MONOCHROME table, soft B&W
    (0x80, 0x80, 0x80, 0x80, 0, 0, 0),    # 09 Portra 400: clean neutral NEF + M-Film 09.LUT (spektrafilm)
    (0x80, 0x80, 0x80, 0x80, 0, 0, 0),    # 10 Gold 200: clean neutral NEF + M-Film 10.LUT (spektrafilm)
    (0x82, 0x7f, 0x80, 0x80, 0, 0, 1),    # 11 Acros 100: native MONOCHROME, deep blacks & crisp micro-contrast
    (0x80, 0x80, 0x80, 0x80, 0, 0, 0),    # 12 Ektar 100: clean neutral NEF + M-Film 12.LUT (spektrafilm)
)


def asset_hash(asset):
    digest = 0x811c9dc5
    for byte in asset:
        digest = ((digest ^ byte) * 0x01000193) & 0xffffffff
    return digest


def make_asset(geometry):
    payload = b"J5S8"+geometry
    payload += bytes(-len(payload) % 4)
    return payload+struct.pack("<I", asset_hash(payload))


def make_films_asset(recipes=DEFAULT_PAGE2_RECIPES):
    assert len(recipes) == 8
    body = b"J5F2" + b"".join(struct.pack("<4B2bB", *r) for r in recipes)
    assert len(body) == 60
    return body + struct.pack("<I", asset_hash(body))


def patch(template, stock, geometry, asset, *, stage=False):
    assert hashlib.sha256(template).hexdigest() == TEMPLATE_HASH
    assert template[AWB_DIAG_ENTRY:PANEL_ARENA_END] == stock[AWB_DIAG_ENTRY:PANEL_ARENA_END]
    assert template[MFILM_ARENA:MFILM_ARENA_END] == stock[MFILM_ARENA:MFILM_ARENA_END]
    assert template[0x367552:0x367554] == b"\x70\x47"
    count, coordinates, palette, records = (0,16,16,16) if stage else struct.unpack_from("<4I", geometry)
    assert coordinates == 16
    recipes_offset = ALLOCATED+16 if stage else (ALLOCATED+8+len(asset)+1+3) & ~3
    quartz_scratch_offset = (recipes_offset + 72 + 15) & ~15
    size = quartz_scratch_offset + 0x8000  # 32 KB (256x64x2) ping-pong Gaussian blur scratch for quartz date stamp
    card_names = ("CARD_X", "CARD_Y", "CARD_WIDTH", "CARD_HEIGHT", "CARD_STEP", "CARD_COUNT")
    grain_names = ("GRAIN_X", "GRAIN_Y", "GRAIN_WIDTH", "GRAIN_HEIGHT")
    date_names = ("DATE_X", "DATE_Y", "DATE_WIDTH", "DATE_HEIGHT")
    roll_names = ("ROLL_X", "ROLL_Y", "ROLL_WIDTH", "ROLL_HEIGHT")
    page_names = ("TABS_X", "TABS_Y", "TAB_WIDTH", "TABS_HEIGHT")
    stage_options = (
        {
            "STAGE_UI": 1,
            "STAGE_HASH": asset_hash(asset),
            "STAGE_POSE_LOADER": POSE_ARENA + RUNTIME_DELTA + 1,
            "LAB_RENDER": (LAB_ARENA + RUNTIME_DELTA) | 1,
            "LAB_TOUCH": (LAB_ARENA + 2 + RUNTIME_DELTA) | 1,
            "LAB_KEY": (LAB_ARENA + 4 + RUNTIME_DELTA) | 1,
            "REW_SWITCH_FILM": (REW_ARENA + 4 + RUNTIME_DELTA) | 1,
            "REW_RUN_ANIM": (REW_ARENA + 6 + RUNTIME_DELTA) | 1,
            "RECIPES_FROM_SETTINGS": recipes_offset - 0x3200,
        }
        if stage
        else {}
    )
    program = compile_shelf(card_constants={
        **stage_options,
        **dict(zip(card_names, SHELF_CARDS)),
        **dict(zip(grain_names, (112,400,156,38) if stage else PANEL_GRAIN)),
        **dict(zip(date_names, (282,400,156,38) if stage else PANEL_DATE)),
        **dict(zip(roll_names, (452,400,156,38) if stage else PANEL_ROLL)),
        **dict(zip(page_names, (168,30,128,38) if stage else PANEL_TABS)),
        "SHELF_TAIL": ALLOCATED,
        "SHELF_READY": READY,
        "SHELF_BYTES": len(asset),
        "SHELF_RECT_COUNT": count,
        "SHELF_COORD_COUNT": (palette-coordinates)//4,
        "SHELF_PALETTE_COUNT": (records-palette)//4,
        "SHELF_PALETTE_OFFSET": palette,
        "SHELF_RECORD_OFFSET": records,
        "MOTION_SELECT": MOTION_ARENA+RUNTIME_DELTA+1,
        "MOTION_COORDINATES": MOTION_ARENA+RUNTIME_DELTA+5,
        "MOTION_TOUCH": MOTION_ARENA+RUNTIME_DELTA+3,
        "STATE_LOAD": MFILM_ARENA+RUNTIME_DELTA+1,
        "STATE_SAVE": MFILM_ARENA+RUNTIME_DELTA+3,
    })
    quartz_program = compile_quartz_date()
    if stage:
        assert len(program) <= PANEL_ARENA_END - PANEL_ARENA, (
            "Panel exceeds arena", len(program), PANEL_ARENA_END - PANEL_ARENA,
        )
        assert template[QUARTZ_ARENA:QUARTZ_ARENA_END] == stock[QUARTZ_ARENA:QUARTZ_ARENA_END]
        for address in range(QUARTZ_ARENA, QUARTZ_ARENA_END, 52):
            assert template[address + 40 : address + 52] == b"0x%08X\r\n\0\0\0\0"
        assert len(quartz_program) <= QUARTZ_ARENA_END - QUARTZ_ARENA, (
            "Quartz exceeds arena", len(quartz_program),
        )
        quartz_file_addr = QUARTZ_ARENA
    else:
        quartz_file_addr = (PANEL_ARENA + len(program) + 3) & ~3
        assert quartz_file_addr + len(quartz_program) <= PANEL_ARENA_END, (
            "Panel + Quartz exceeds arena", quartz_file_addr + len(quartz_program) - PANEL_ARENA,
        )
    mfilm_program = compile_mfilm_ext(
        recipes_offset,
        quartz_addr=(quartz_file_addr + RUNTIME_DELTA) | 1,
        quartz_scratch_offset=quartz_scratch_offset,
        lut_addr=((LUT_ARENA + RUNTIME_DELTA) | 1) if stage else 0,
        rew_base=(REW_ARENA + RUNTIME_DELTA) if stage else 0,
        stage=stage,
    )
    assert len(mfilm_program) <= MFILM_ARENA_END-MFILM_ARENA, ("M-Film ext exceeds arena", len(mfilm_program))
    # These 11 print format strings belong to the retired TCameraInfo logger;
    # its final basic block ends at 0x3684a4. Live code resumes before the pool.
    assert template[MOTION_ARENA:MOTION_ARENA_END] == stock[MOTION_ARENA:MOTION_ARENA_END]
    for address in range(MOTION_ARENA, MOTION_ARENA_END, 56):
        assert template[address+46:address+56] == b"0x%08X\r\n\0\0"
    for addr in range(MOTION_ARENA-1024, MOTION_ARENA, 2):
        op, = struct.unpack_from("<H", template, addr)
        if (op & 0xf800) in (0xa000, 0x4800):
            target = ((addr + 4) & ~3) + 4*(op & 255)
            if MOTION_ARENA <= target < MOTION_ARENA_END:
                assert 0x368430 <= addr <= 0x368496 and (target-MOTION_ARENA) % 56 == 0
    motion = compile_assembly((f".set STAGE_UI,1\n.set SHELF_BYTES,{len(asset)}\n.set STAGE_HASH,{stage_options['STAGE_HASH']}\n" if stage else "") + f".set PANEL_REDRAW,{(PANEL_ARENA+RUNTIME_DELTA)|1}\n"
                              f".set TAIL_FROM_SETTINGS,{ALLOCATED-0x3200}\n" +
                              (HERE/"shelf-motion.s").read_text())
    assert len(motion) <= MOTION_ARENA_END - MOTION_ARENA
    result = bytearray(template)
    if stage:
        assert template[POSE_ARENA:POSE_ARENA_END] == stock[POSE_ARENA:POSE_ARENA_END]
        pose_loader = compile_assembly(
            f".set LAB_STATE_SAVE,{(MFILM_ARENA + 2 + RUNTIME_DELTA) | 1}\n"
            f".set REW_RUN_ANIM,{(REW_ARENA + 6 + RUNTIME_DELTA) | 1}\n"
            + (HERE / "stage-pose.s").read_text()
        )
        assert len(pose_loader) <= POSE_ARENA_END - POSE_ARENA, ("Stage pose loader exceeds arena", len(pose_loader))
        result[POSE_ARENA:POSE_ARENA+len(pose_loader)] = pose_loader
        assert template[REW_ARENA:REW_ARENA_END] == stock[REW_ARENA:REW_ARENA_END]
        rew_prog = compile_assembly(
            f".set REW_STATE_SAVE,{(MFILM_ARENA + 2 + RUNTIME_DELTA) | 1}\n"
            + (HERE / "rewind-and-rolls.s").read_text()
        )
        assert len(rew_prog) <= REW_ARENA_END - REW_ARENA, ("Rewind/Rolls exceeds arena", len(rew_prog))
        result[REW_ARENA:REW_ARENA+len(rew_prog)] = rew_prog
        # Hook Delete / Fn shortcut dispatcher at 0x3ef446 (file 0x36f496, replacing bl #0x28dbae) -> rew_shortcut_open_film (REW_ARENA + 10)
        SHORTCUT_DISPATCH_SITE = 0x36f496
        assert template[SHORTCUT_DISPATCH_SITE:SHORTCUT_DISPATCH_SITE + 4] == stock[SHORTCUT_DISPATCH_SITE:SHORTCUT_DISPATCH_SITE + 4]
        result[SHORTCUT_DISPATCH_SITE:SHORTCUT_DISPATCH_SITE + 4] = thumb_bl(SHORTCUT_DISPATCH_SITE, REW_ARENA + 10)
        assert template[LAB_ARENA:LAB_ARENA_END] == stock[LAB_ARENA:LAB_ARENA_END]
        for address in range(LAB_ARENA, LAB_ARENA_END, 52):
            assert template[address + 40 : address + 52] == b"0x%08X\r\n\0\0\0\0"
        lab_prog = compile_assembly(
            f".set PANEL_REDRAW,{(PANEL_ARENA+RUNTIME_DELTA)|1}\n"
            f".set LAB_RECIPES_FROM_SETTINGS,{recipes_offset - 0x3200}\n"
            f".set LAB_STATE_SAVE,{(MFILM_ARENA + 2 + RUNTIME_DELTA) | 1}\n"
            + (HERE / "stage-lab.s").read_text()
        )
        assert len(lab_prog) <= LAB_ARENA_END - LAB_ARENA, ("Stage lab exceeds arena", len(lab_prog))
        result[LAB_ARENA:LAB_ARENA+len(lab_prog)] = lab_prog
        assert template[LUT_ARENA:LUT_ARENA_END] == stock[LUT_ARENA:LUT_ARENA_END]
        lut_prog = compile_lut_engine(quartz_scratch_offset, hud_prog_addr=(HUD_ARENA + 2 + RUNTIME_DELTA) | 1)
        assert len(lut_prog) <= LUT_ARENA_END - LUT_ARENA, ("LUT engine exceeds arena", len(lut_prog))
        result[LUT_ARENA:LUT_ARENA+len(lut_prog)] = lut_prog
        assert template[HUD_ARENA:HUD_ARENA_END] == stock[HUD_ARENA:HUD_ARENA_END]
        hud_prog = compile_assembly(
            f".set PANEL_TAIL_FROM_SETTINGS, {ALLOCATED - 0x3200:#x}\n"
            + (HERE / "hud-overlay.s").read_text()
        )
        assert len(hud_prog) <= HUD_ARENA_END - HUD_ARENA, ("HUD overlay exceeds arena", len(hud_prog))
        result[HUD_ARENA:HUD_ARENA+len(hud_prog)] = hud_prog
        assert result[SWAP_HUD_SITE:SWAP_HUD_SITE+4] == thumb_bl(SWAP_HUD_SITE, 0x12ff90)
        result[SWAP_HUD_SITE:SWAP_HUD_SITE+4] = thumb_bl(SWAP_HUD_SITE, HUD_ARENA)
    result[MOTION_ARENA:MOTION_ARENA+len(motion)] = motion
    result[AWB_DIAG_ENTRY:AWB_DIAG_ENTRY+2] = b"\x70\x47"  # bx lr
    result[PANEL_ARENA:PANEL_ARENA+len(program)] = program
    result[quartz_file_addr:quartz_file_addr+len(quartz_program)] = quartz_program
    result[MFILM_ARENA:MFILM_ARENA+len(mfilm_program)] = mfilm_program
    assert struct.unpack_from("<I", result, 0x9f790) == (ALLOCATED,)
    struct.pack_into("<I", result, 0x9f790, size)
    for slot, original, offset in (
        (DISPLAY_REDRAW_SLOT, 0x2767f8, 0),
        (DISPLAY_REFRESH_SLOT, 0x2768d0, 2),
        (DISPLAY_INIT_SLOT, 0x39b798, 4),
        (0x11c, 0x277340, 6),
        (0x120, 0x277520, 8),
        (0x124, 0x277718, 10),
        (0x128, 0x2777e0, 12),
        (0x12c, 0x277818, 14),
        (0x168, 0x277af8, 16),
        (0x198, 0x278516, 18),
        (0x22c, 0x279b1a, 20),
    ):
        file_offset = FILM_DISPLAY_VTABLE-RUNTIME_DELTA+slot
        assert struct.unpack_from("<I", result, file_offset) == (original+RUNTIME_DELTA+1,)
        struct.pack_into("<I", result, file_offset, PANEL_ARENA+RUNTIME_DELTA+offset+1)
    slide_hook = PANEL_ARENA+22
    for site in SLIDE_DAMAGE_SITES:
        assert result[site:site+4] == thumb_bl(site, 0x34e1d6)
        result[site:site+4] = thumb_bl(site, slide_hook)
    assert result[SLIDE_RUN_SITE:SLIDE_RUN_SITE+4] == thumb_bl(SLIDE_RUN_SITE, 0x331d66)
    result[SLIDE_RUN_SITE:SLIDE_RUN_SITE+4] = thumb_bl(SLIDE_RUN_SITE, slide_hook+2)
    assert result[TOUCH_HITTEST_SITE:TOUCH_HITTEST_SITE+4] == b"\x02\xa9\xb8\x47"
    result[TOUCH_HITTEST_SITE:TOUCH_HITTEST_SITE+4] = thumb_bl(TOUCH_HITTEST_SITE, slide_hook+4)
    assert struct.unpack_from("<I", result, IENUJPEG_VTABLE_ENCODE)[0] == IENUJPEG_STOCK_ENCODE
    struct.pack_into("<I", result, IENUJPEG_VTABLE_ENCODE, (MFILM_ARENA+4+RUNTIME_DELTA) | 1)
    assert struct.unpack_from("<I", result, LIVEVIEW_CB1_SLOT)[0] == LIVEVIEW_STOCK_CB1
    struct.pack_into("<I", result, LIVEVIEW_CB1_SLOT, (MFILM_ARENA+8+RUNTIME_DELTA) | 1)
    assert result[FILM_CONTROLS_SITE:FILM_CONTROLS_SITE+4] == thumb_bl(FILM_CONTROLS_SITE, 0x367558)
    result[FILM_CONTROLS_SITE:FILM_CONTROLS_SITE+4] = thumb_bl(FILM_CONTROLS_SITE, MFILM_ARENA+6)
    # After all resource pointers are bound, prepare the clone once before user interaction.
    # Initialize the M-Film bytes inside the private clone, before its address is published.
    for site, original, offset in (
        (0xf5b4a, thumb_bl(0xf5b4a, 0x150264), 10),
        (0x367f54, bytes.fromhex("25606560"), 12),
    ):
        assert result[site:site+4] == original, f"Unexpected startup instructions at {site:#x}"
        result[site:site+4] = thumb_bl(site, MFILM_ARENA + offset)
    start, length = struct.unpack_from(">II", result, 0x40)
    end = start+length
    struct.pack_into(">H", result, end-2, binascii.crc_hqx(result[start:end-2], 0))
    struct.pack_into(">H", result, end, binascii.crc_hqx(result[:end], 0))
    return bytes(result), program, mfilm_program, size, slide_hook, recipes_offset


class CardModel:
    """Model SD I/O (SHELF.BIN, STATE.BIN, FILMS.BIN) and verify M-Film capture hooks."""
    def __init__(self, asset, films_asset, heap_size, slide_hook, recipes_offset):
        self.asset = asset
        self.films_asset = films_asset
        self.heap_size = heap_size
        self.slide_hook = slide_hook
        self.recipes_offset = recipes_offset
        self.state_bytes = None
        self.cases = []
        self.input_cases = []
        self.paint_counts = []

    def verify_io(self, camera, call, widget, verify_fallback):
        hooks = {
            0x39b798: "initialize", 0x3a10: "manager", 0x3908: "allocate",
            0x3660: "open", 0x36f8: "read", 0x3746: "write", 0x37d2: "close",
            0x3942: "release", 0x370b6e: "rows",
        }
        manager, handle = 0x4003a000, 0x4003a080
        file_bytes = self.asset
        open_target = None
        block_read = False
        events = []
        shelf_path = ("/sd0/"+ASSET_PATH.as_posix()).encode()+b"\x00"
        state_path = ("/sd0/"+STATE_PATH.as_posix()).encode()+b"\x00"
        films_path = ("/sd0/"+FILMS_PATH.as_posix()).encode()+b"\x00"

        def dispatch(cpu, address, _length, _context):
            nonlocal open_target
            a, b, c, d = [cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
            name = hooks[address-RUNTIME_DELTA]
            if name == "initialize":
                assert a == widget
                result = 0x17
            elif name == "rows":
                assert a == widget
                events.append(name)
                cpu.reg_write(UC_ARM_REG_PC, 0x279531+RUNTIME_DELTA)
                return
            elif name == "manager":
                result = manager
            elif name == "allocate":
                assert a == manager
                result = handle
            elif name == "open":
                assert a == handle and d == 0x20 and open_target is None
                raw = bytes(cpu.mem_read(b, max(len(shelf_path), len(state_path), len(films_path))))
                if raw.startswith(shelf_path):
                    assert c == 0
                    if file_bytes is not None:
                        open_target = "shelf"
                        result = 0
                    else:
                        result = 0xffffffff
                elif raw.startswith(state_path):
                    if c == 0:
                        if self.state_bytes is not None:
                            open_target = "state_read"
                            result = 0
                        else:
                            result = 0xffffffff
                    else:
                        assert c == 0x301
                        open_target = "state_write"
                        result = 0
                elif raw.startswith(films_path):
                    assert c == 0
                    if self.films_asset is not None:
                        open_target = "films_read"
                        result = 0
                    else:
                        result = 0xffffffff
                else:
                    raise AssertionError(f"Unexpected SD path: {raw!r}")
            elif name == "read":
                assert a == handle and b == 0 and open_target in ("shelf", "state_read", "films_read")
                if open_target == "shelf":
                    assert c == HEAP+ALLOCATED+8 and d == len(self.asset)+1
                    if block_read:
                        result = 0xffffffff
                    else:
                        output = file_bytes[:d]
                        cpu.mem_write(c, output)
                        out_count, = read(cpu, cpu.reg_read(UC_ARM_REG_SP), "<I")
                        write(cpu, out_count, "<I", len(output))
                        result = 0
                elif open_target == "state_read":
                    output = self.state_bytes[:d]
                    cpu.mem_write(c, output)
                    out_count, = read(cpu, cpu.reg_read(UC_ARM_REG_SP), "<I")
                    write(cpu, out_count, "<I", len(output))
                    result = 0
                else:
                    output = self.films_asset[:d]
                    cpu.mem_write(c, output)
                    out_count, = read(cpu, cpu.reg_read(UC_ARM_REG_SP), "<I")
                    write(cpu, out_count, "<I", len(output))
                    result = 0
            elif name == "write":
                assert a == handle and b == 0 and open_target == "state_write"
                self.state_bytes = bytes(cpu.mem_read(c, d))
                out_count, = read(cpu, cpu.reg_read(UC_ARM_REG_SP), "<I")
                write(cpu, out_count, "<I", d)
                result = 0
            elif name == "close":
                assert a == handle and open_target is not None
                open_target = None
                result = 0
            else:
                assert a == manager and b == handle and open_target is None
                result = 0
            events.append(name)
            cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for a in hooks:
            camera.hook_add(UC_HOOK_CODE, dispatch, begin=a+RUNTIME_DELTA, end=a+RUNTIME_DELTA)

        slot, = read(camera, FILM_DISPLAY_VTABLE+DISPLAY_INIT_SLOT, "<I")
        entry = (slot & ~1)-RUNTIME_DELTA
        tail = HEAP+ALLOCATED
        write(camera, widget+0x38, "<H", 329)
        assert call(entry, widget) == 0x17 and events == ["initialize"]
        assert read(camera, tail+6, "<B") == (0,)
        write(camera, widget+0x38, "<H", FILM_NODE)
        assert call("set_style", 2) == 1
        damaged = self.asset[:-17]+bytes([self.asset[-17] ^ 1])+self.asset[-16:]
        _, _, _, first_record = struct.unpack_from("<4I", self.asset, 4)

        def changed(offset, value):
            data = bytearray(self.asset[4:-4])
            data[offset:offset+len(value)] = value
            return make_asset(data)

        cases = (
            ("valid", self.asset, False, READY),
            ("missing after valid", None, False, 0),
            ("empty", b"", False, 0),
            ("short", self.asset[:-1], False, 0),
            ("too large", self.asset+b"X", False, 0),
            ("obsolete asset version", b"J5S7"+self.asset[4:], False, 0),
            ("bad layout", changed(4, struct.pack("<I", 20)), False, 0),
            ("bad hash", damaged, False, 0),
            ("bad coordinate", changed(16, struct.pack("<f", float("nan"))), False, 0),
            ("bad mask high", changed(first_record, b"\x54"), False, 0),
            ("bad palette index", changed(first_record+1, b"\xff"), False, 0),
            ("bad coordinate index", changed(first_record+2, b"\xff\xff"), False, 0),
            ("read error", self.asset, True, 0),
            ("valid after failures", self.asset, False, READY),
        )
        for name, file_bytes, block_read, expected in cases:
            events.clear()
            call(0x2794c0, widget)
            assert read(camera, tail, "<I") == (expected,), name
            assert bytes(camera.mem_read(HEAP+self.heap_size, 16)) == b"J5 MENU CANARY!!"
            if expected:
                assert bytes(camera.mem_read(tail+8, len(self.asset))) == self.asset
                assert read(camera, tail+5, "<B") == (2,)
                assert read(camera, tail+6, "<B") == (1,)
                assert read(camera, HEAP+0x3200+21, "<B") == (1,), "FILMS.BIN must load"
            else:
                verify_fallback()
            assert open_target is None
            self.cases.append(name)

    def verify_mfilm_capture(self, camera, call, settings, redraw, yuv_buf, job_obj, desc):
        # Map 5MB buffer at 0x40200000 for 2000x1200 full-size YUV422 frame test.
        yuv_buf = 0x40200000
        camera.mem_map(yuv_buf, 0x500000)
        # Fill 2000 bytes sample pattern (Y=128, U=120, Y=128, V=136), rest zeros.
        pattern = bytes([128, 120, 128, 136]) * 500
        camera.mem_write(yuv_buf, pattern)
        camera.mem_write(job_obj, bytes(0x20))
        camera.mem_write(desc, bytes(0x64))
        write(camera, job_obj+0x0c, "<I", desc)
        write(camera, desc+0x00, "<I", yuv_buf)

        # Mock stock IENUJPEG::vtable[0] (0x00080d59) to verify tail-call preserves (r0=svc, r1=id, r2=job).
        svc_obj, req_id = 0x4003b500, 0xf0061246
        encode_calls = []

        def stock_encode_hook(cpu, _address, _size, _ctx):
            encode_calls.append((cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1), cpu.reg_read(UC_ARM_REG_R2)))
            cpu.reg_write(UC_ARM_REG_R0, 0xf0000000)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        enc_hook = camera.hook_add(
            UC_HOOK_CODE, stock_encode_hook,
            begin=IENUJPEG_STOCK_ENCODE & ~1, end=IENUJPEG_STOCK_ENCODE & ~1,
        )

        # 1. Screennail (1616x1080): must NOT increment shots or touch YUV buffer.
        write(camera, desc+0x0c, "<I", 1616)
        write(camera, desc+0x10, "<I", 1080)
        write(camera, settings+1, "<B", 1)   # Grain FINE
        write(camera, settings+3, "<B", 1)   # Roll 12 EXP
        write(camera, settings+20, "<B", 0)  # shots = 0
        write(camera, settings+22, "<B", 0)  # Date Stamp OFF
        write(camera, settings+23, "<B", 0xff)  # Already booted for synthetic capture tests
        redraw.clear()
        encode_calls.clear()
        ret = call(MFILM_ARENA+4, svc_obj, req_id, job_obj)
        assert ret == 0xf0000000 and encode_calls == [(svc_obj, req_id, job_obj)]
        assert read(camera, settings+20, "<B") == (0,)
        assert bytes(camera.mem_read(yuv_buf, len(pattern))) == pattern
        assert "dcache clean" not in redraw

        # 2. Full-size JPEG (2000x1200) with Grain OFF: increments shots 0->1, YUV untouched.
        write(camera, desc+0x0c, "<I", 2000)
        write(camera, desc+0x10, "<I", 1200)
        write(camera, settings+1, "<B", 0)
        write(camera, settings+48, "<I", 1)  # capture_armed = 1
        redraw.clear()
        encode_calls.clear()
        ret = call(MFILM_ARENA+4, svc_obj, req_id, job_obj)
        assert ret == 0xf0000000 and encode_calls == [(svc_obj, req_id, job_obj)]
        assert read(camera, settings+20, "<B") == (1,)
        assert read(camera, settings+48, "<I") == (0,)  # disarmed for NEF embedded 5568px
        assert bytes(camera.mem_read(yuv_buf, len(pattern))) == pattern
        assert "dcache clean" not in redraw

        # 2b. Second full-size JPEG without re-arming (RAW+JPG NEF embedded preview): 0ms skip!
        write(camera, settings+1, "<B", 3)   # Even with Grain HIGH, must skip!
        encode_calls.clear()
        ret = call(MFILM_ARENA+4, svc_obj, req_id, job_obj)
        assert ret == 0xf0000000 and encode_calls == [(svc_obj, req_id, job_obj)]
        assert read(camera, settings+20, "<B") == (1,)  # shots NOT incremented again
        assert bytes(camera.mem_read(yuv_buf, len(pattern))) == pattern
        assert "dcache clean" not in redraw

        # 3. Full-size JPEG (2000x1200) with Grain HIGH (3) + Date Stamp ON:
        # Mock Nikon RTC ClockService (0x32d81a -> vtable[+0x18]) returning 2026-11-21 (26, 11, 21).
        rtc_obj, rtc_vt, rtc_fn = 0x4003b400, 0x4003b420, 0x4003b480
        write(camera, rtc_obj, "<I", rtc_vt)
        write(camera, rtc_vt+0x18, "<I", rtc_fn | 1)

        def rtc_hook(cpu, address, _size, _ctx):
            if address == 0x32d81a + RUNTIME_DELTA:
                cpu.reg_write(UC_ARM_REG_R0, rtc_obj)
            else:
                out_ptr = cpu.reg_read(UC_ARM_REG_R1)
                cpu.mem_write(out_ptr, bytes([26, 11, 21, 19, 20, 0, 0, 0]))
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        h1 = camera.hook_add(UC_HOOK_CODE, rtc_hook, begin=0x32d81a+RUNTIME_DELTA, end=0x32d81a+RUNTIME_DELTA)
        h2 = camera.hook_add(UC_HOOK_CODE, rtc_hook, begin=rtc_fn, end=rtc_fn)
        write(camera, settings+1, "<B", 3)   # Grain HIGH (+-14)
        write(camera, settings+22, "<B", 1)  # Date Stamp ON
        write(camera, settings+48, "<I", 1)  # Re-arm for next shot
        redraw.clear()
        encode_calls.clear()
        stop, stack = 0x400f0000, 0x4007f000
        camera.reg_write(UC_ARM_REG_R0, svc_obj)
        camera.reg_write(UC_ARM_REG_R1, req_id)
        camera.reg_write(UC_ARM_REG_R2, job_obj)
        camera.reg_write(UC_ARM_REG_SP, stack)
        camera.reg_write(UC_ARM_REG_LR, stop | 1)
        camera.emu_start((MFILM_ARENA+4+RUNTIME_DELTA) | 1, stop, count=60_000_000)
        camera.hook_del(h1)
        camera.hook_del(h2)
        assert camera.reg_read(UC_ARM_REG_PC) == stop and camera.reg_read(UC_ARM_REG_SP) == stack
        assert encode_calls == [(svc_obj, req_id, job_obj)]
        assert read(camera, settings+20, "<B") == (2,)
        assert "dcache clean" in redraw
        after = bytes(camera.mem_read(yuv_buf, len(pattern)))
        luma_diffs = [after[i] - pattern[i] for i in range(0, len(pattern), 2)]
        chroma_diffs = [after[i] - pattern[i] for i in range(1, len(pattern), 2)]
        assert all(-28 <= d <= 28 for d in luma_diffs) and any(abs(d) > 7 for d in luma_diffs)
        assert all(d == 0 for d in chroma_diffs), "Chroma bytes must never be altered by luma grain"
        # Check optical Gaussian halation quartz Date Stamp ('26 11 21) in YVYU at bottom-right:
        # 2000x1200 uses 1x scale: x0=2000-288=1712, y0=1200-96=1104.
        # Digit '2' (cx=10+16=26) top seg center at (mx=36, my=12) -> (x=1748, y=1116), outer halo at (x=1748, y=1112).
        core_y0, core_v, core_y1, core_u = read(camera, yuv_buf + (1116*2000 + 1748)*2, "<4B")
        assert core_y0 >= 180 and core_v >= 175 and core_u <= 85, (
            f"Expected glowing amber-orange Gaussian core, got {(core_y0, core_v, core_y1, core_u)}"
        )
        halo_y0, halo_v, halo_y1, halo_u = read(camera, yuv_buf + (1112*2000 + 1748)*2, "<4B")
        assert 20 < halo_y0 < core_y0 and halo_v > 60, (
            f"Expected smooth Gaussian red-orange outer halation halo, got {(halo_y0, halo_v, halo_y1, halo_u)}"
        )

        # 4. Shot counter caps at Roll limit (12 EXP).
        write(camera, settings+1, "<B", 0)
        write(camera, settings+22, "<B", 0)
        write(camera, settings+20, "<B", 12)
        write(camera, settings+48, "<I", 1)  # Re-arm for next shot
        call(MFILM_ARENA+4, svc_obj, req_id, job_obj)
        assert read(camera, settings+20, "<B") == (12,)
        camera.hook_del(enc_hook)
        self.input_cases.append("IENUJPEG::vtable[0] hook intercepts all full-size JPEGs (>=2000x1200), skips screennails, increments shot counter, applies 4-level YVYU luma grain, draws quartz-orange 'YY MM DD Date Stamp, and cleans D-cache")

        # 5. Verify Page-2 extended film controls (CineStill 800T, Velvia 50, Tri-X 400 B&W, Ilford HP5 B&W).
        r5_slot = 0x4003b300
        r7_info = 0x4003b340
        write(camera, r5_slot, "<I", 0x12345678)
        write(camera, settings+23, "<B", 0xff)  # Already booted for synthetic recipe sweep
        for style, exp in zip(range(4, 12), DEFAULT_PAGE2_RECIPES):
            write(camera, settings+0, "<B", style)
            camera.mem_write(r7_info, bytes(0x40))
            write(camera, r7_info+44, "<I", 0x015a0df0)  # Standard table
            write(camera, r7_info+0x14, "<B", 0)         # Auto WB
            write(camera, r7_info+0x27, "<3B", 2, 3, 4)  # Pre-dirty filter/toning to confirm zeroing on B&W
            camera.reg_write(UC_ARM_REG_R5, r5_slot)
            camera.reg_write(UC_ARM_REG_R7, r7_info)
            ret = call(MFILM_ARENA+6)
            assert ret == 0x12345678
            c, b, s, h = read(camera, r7_info+0x23, "<4B")
            ab, gm = read(camera, r7_info+0x1c, "<2b")
            mono, = read(camera, r7_info+0x20, "<B")
            tbl, = read(camera, r7_info+44, "<I")
            mode = exp[6]
            exp_mono = 1 if mode == 1 else 0
            exp_tbl = {0: 0x015a0df0, 1: 0x015ade1c, 2: 0x015a98b8, 3: 0x015b2380, 4: 0x015b68e4}[mode]
            assert (c, b, s, h, ab, gm, mono, tbl) == (*exp[:6], exp_mono, exp_tbl), (style, (c, b, s, h, ab, gm, mono, hex(tbl)))
            if mode == 1:
                assert read(camera, r7_info+0x27, "<3B") == (0x80, 0x80, 0x84), "Monochrome must set Nikon 0x80-biased Filter=0x80, Toning=0x80 (B&W), Level=0x84"

        # 6. Verify cold-boot auto-restore (without opening Film Menu!):
        # Persist style=7 (Ilford HP5), grain=2, roll=3, shots=5, date=1, then zero RAM and call 0x51cfc hook.
        write(camera, settings+0, "<B", 7)
        write(camera, settings+1, "<B", 2)
        write(camera, settings+3, "<B", 3)
        write(camera, settings+20, "<B", 5)
        write(camera, settings+22, "<B", 1)
        call(MFILM_ARENA+2, settings)          # save_film_state -> J5R2
        camera.mem_write(settings, bytes(24))  # Simulate cold reboot (RAM zeroed, menu never opened!)
        camera.mem_write(r7_info, bytes(0x40))
        write(camera, r7_info+44, "<I", 0x015a0df0)
        camera.reg_write(UC_ARM_REG_R5, r5_slot)
        camera.reg_write(UC_ARM_REG_R7, r7_info)
        assert call(MFILM_ARENA+6) == 0x12345678
        assert read(camera, settings+0, "<B") == (7,)
        assert read(camera, settings+1, "<B") == (2,)
        assert read(camera, settings+3, "<B") == (3,)
        assert read(camera, settings+20, "<B") == (5,)
        assert read(camera, settings+21, "<B") == (1,)
        assert read(camera, settings+22, "<B") == (1,)
        assert read(camera, settings+23, "<B") == (0xff,)
        assert read(camera, r7_info+44, "<I") == (0x015ade1c,)
        assert read(camera, settings+38, "<B") == (ord("0"),) and read(camera, settings+40, "<B") == (ord("8"),)

        # 7. Verify LiveView GUI-thread boot auto-restore hook (0x31339c) follows resource startup
        #    and restores STATE.BIN + FILMS.BIN without ever pressing MENU!
        lv_calls = []

        def lv_stock_hook(cpu, _address, _size, _ctx):
            lv_calls.append((cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1), cpu.reg_read(UC_ARM_REG_R2)))
            cpu.reg_write(UC_ARM_REG_R0, 0xf0000000)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        lvh = camera.hook_add(
            UC_HOOK_CODE, lv_stock_hook,
            begin=LIVEVIEW_STOCK_CB1 & ~1, end=LIVEVIEW_STOCK_CB1 & ~1,
        )
        # Resource binding succeeded but early allocation failed; LiveView retries it.
        write(camera, 0x8092e988, "<I", 0x00fe6fe4)
        camera.mem_write(settings, bytes(24))
        assert call(MFILM_ARENA+8, 1, 2, 3) == 0xf0000000
        camera.hook_del(lvh)
        assert lv_calls == [(1, 2, 3)]
        assert read(camera, 0x8092e988, "<I") == (HEAP,)
        assert read(camera, settings+0, "<B") == (7,) and read(camera, settings+23, "<B") == (0xff,)
        assert read(camera, settings+38, "<B") == (ord("0"),) and read(camera, settings+40, "<B") == (ord("8"),)
        self.input_cases.append("LiveView GUI-thread boot hook auto-restores STATE.BIN + FILMS.BIN and updates Film10 01..12 menu label without pressing MENU")
        self.input_cases.append("cold-boot auto-restore loads STATE.BIN + FILMS.BIN on first LiveView/capture frame without opening Film Menu")
        self.input_cases.append("Page-2 film stocks select native MONOCHROME (zero tint) / VIVID / STANDARD tables with M-Film tuning")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("decoded_template", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    template = args.decoded_template.read_bytes()
    stock = (ROOT/"J5_0101.decoded.bin").read_bytes()
    boxes = shelf_geometry(panel=True)
    geometry = encode_geometry(boxes)
    asset = make_asset(geometry)
    films_asset = make_films_asset()
    candidate, program, mfilm_program, heap_size, slide_hook, recipes_offset = patch(template, stock, geometry, asset)
    boot_cases = verify_cold_boot(candidate, films_asset, heap_size, MFILM_ARENA)
    model = CardModel(asset, films_asset, heap_size, slide_hook, recipes_offset)
    states = verify(candidate, program, boxes, card_model=model)

    modified = bytearray(geometry)
    _, _, palette, records = struct.unpack_from("<4I", geometry)
    background = boxes[0][1]
    alternate = (46, 33, 27, 255)
    swatch = next(i for i in range(palette, records, 4) if modified[i:i+4] == bytes(background))
    modified[swatch:swatch+4] = bytes(alternate)
    alternate_boxes = [(choice, alternate if color == background else color, rect) for choice, color, rect in boxes]
    alternate_states = verify(
        candidate, program, alternate_boxes,
        card_model=CardModel(make_asset(modified), films_asset, heap_size, slide_hook, recipes_offset),
    )
    assert len(states) == len(alternate_states) == 4
    assert all(a.tobytes() != b.tobytes() for a, b in zip(states, alternate_states))

    base, _ = inspect((ROOT/"upstream/J5_0101_patched_v11.1.bin").read_bytes())
    captures = verify_capture_package(base, entry_points(packaged=True), candidate, heap_size=heap_size, model_absent_sd=True)
    update = transform(candidate)
    checked, report = inspect(update)
    assert checked == candidate and captures == 47
    asset_file = args.output/ASSET_PATH
    asset_file.parent.mkdir(parents=True, exist_ok=True)
    asset_file.write_bytes(asset)
    films_file = args.output/FILMS_PATH
    films_file.write_bytes(films_asset)
    update_file = args.output/"J5_0101.bin"
    update_file.write_bytes(update)
    assert asset_file.read_bytes() == asset and films_file.read_bytes() == films_asset and update_file.read_bytes() == update
    report.update(
        asset=ASSET_PATH.as_posix(), asset_sha256=hashlib.sha256(asset).hexdigest(), asset_bytes=len(asset),
        films_asset=FILMS_PATH.as_posix(), films_sha256=hashlib.sha256(films_asset).hexdigest(), films_bytes=len(films_asset),
        new_program_bytes=len(program), mfilm_ext_bytes=len(mfilm_program), menu_heap_bytes=heap_size,
        drawing_states=len(states), alternate_asset_states=len(alternate_states),
        motion_preview_frames=len(model.motion_frames),
        paint_counts=[dict(rectangles=n, color_changes=c) for n, c in model.paint_counts],
        cold_boot_cases=boot_cases, sd_fixture_cases=model.cases, input_cases=model.input_cases, native_capture_cases=captures,
        hardware_validated=False,
    )
    states[-1].save(args.output/"film-panel.png")
    frames = model.motion_frames
    frames[0].save(args.output/"shelf-swipe.gif", save_all=True, append_images=frames[1:],
                   duration=[550, 160, 220, 110, 110, 850], loop=0, disposal=2)
    package = args.output/"J5-MFilm-v14.zip"
    card_files = (update_file, asset_file, films_file)
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in card_files:
            archive.write(path, path.relative_to(args.output))
    with zipfile.ZipFile(package) as archive:
        assert archive.testzip() is None
        for path in card_files:
            assert archive.read(path.relative_to(args.output).as_posix()) == path.read_bytes()
    (args.output/"verification.json").write_text(json.dumps(report, indent=2)+"\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
