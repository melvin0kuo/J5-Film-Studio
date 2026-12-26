#!/usr/bin/env python3
"""Exercise the three-page, twelve-film M-Film panel against J5 C1.01 in Unicorn."""
import argparse
import hashlib
import itertools
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from unicorn import UC_HOOK_CODE, UC_PROT_EXEC, UC_PROT_READ
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R6, UC_ARM_REG_SP,
)

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent.parent)]
from style_switch_model import RUNTIME_DELTA, entry_points, open_camera
from verify_menu_layout import constructor, verify_ui_setting_roundtrip, read, write
from verify_package_layout import ALLOCATED

WIDTH, HEIGHT = 720, 480
PROGRAM, VTABLE, WIDGET = 0x400a0000, 0x40032000, 0x40034000
DRAW_SLOT = 0x198
FULL_WIDTH_SLOT = 0x22c
NATIVE_VTABLE = 0x161dc90
SHELF_CARDS = (32, 121, 152, 253, 168, 4)  # x, y, width, height, spacing, count
FILM_DISPLAY_VTABLE = 0x1616b14
FILM_NODE = 332
PANEL_GRAIN = (32, 387, 210, 42)
PANEL_DATE = (255, 387, 210, 42)
PANEL_ROLL = (478, 387, 210, 42)
PANEL_TABS = (304, 36, 128, 56)  # first x, y, width per tab, height
TEMPLATE_HASH = "4dc8aa1ce81b26c28372cfe7d355dcfe3ddbf4020ad847cfb1f0b1dcefc9763e"

FILMS = (
    # Page 1/3 (0..3): Film10 3D-LUT color recipes
    ("Original", (168, 176, 177), "NEUTRAL"),
    ("Fuji Soft", (118, 179, 133), "COOL GREEN"),
    ("Leica Vivid", (213, 104, 98), "HIGH CONTRAST"),
    ("Kodak Warm", (233, 172, 76), "AMBER TONES"),
    # Page 2/3 (4..7): Tungsten, Slide & Classic B&W
    ("CineStill", (88, 176, 198), "800T TUNGSTEN"),
    ("Velvia 50", (174, 114, 194), "VIVID SLIDE"),
    ("Tri-X 400", (228, 198, 72), "CLASSIC B&W"),
    ("Ilford HP5", (196, 200, 198), "SOFT B&W"),
    # Page 3/3 (8..11): M-Film Iconic Stocks (5 native Nikon tables!)
    ("Portra 400", (228, 178, 134), "WARM PORTRAIT"),
    ("Gold 200", (236, 186, 68), "SUNNY AMBER"),
    ("Acros 100", (156, 166, 172), "DEEP B&W"),
    ("Ektar 100", (222, 92, 74), "VIVID COLOR"),
)


def shelf_geometry(*, panel=True):
    boxes = []
    font = ImageFont.load_default()
    ink = (229, 232, 224)
    pale = (155, 167, 156)
    lime = (197, 221, 142)

    def box(x, y, w, h, color, mask=255):
        assert 0 <= x < x+w <= WIDTH and 0 <= y < y+h <= HEIGHT
        boxes.append((mask, (*color, 255), (x, y, w, h)))

    def text(x, y, caption, color, scale=1, mask=255):
        left, top, right, bottom = font.getbbox(caption)
        glyph = Image.new("L", (right-left+1, bottom-top+1))
        ImageDraw.Draw(glyph).text((-left, -top), caption, font=font, fill=255)
        active = {}
        for row in range(glyph.height+1):
            start = None
            runs = {}
            if row < glyph.height:
                for col in range(glyph.width+1):
                    visible = col < glyph.width and glyph.getpixel((col, row)) >= 128
                    if visible and start is None:
                        start = col
                    elif not visible and start is not None:
                        run = (start, col-start)
                        runs[run] = active.pop(run, row)
                        start = None
            for (start, width), first in active.items():
                box(x+start*scale, y+first*scale, width*scale, (row-first)*scale, color, mask)
            active = runs

    box(0, 0, WIDTH, HEIGHT, (17, 21, 20))
    box(32, 36, 4, 56, lime)
    text(48, 36, "LOADED FILM", pale, 2)
    for index, (name, _, _) in enumerate(FILMS):
        text(48, 65, name, ink, 3, 72 + index)

    tab_x, tab_y, tab_w, tab_h = PANEL_TABS
    for page, label in enumerate(("01-04", "05-08", "09-12")):
        x = tab_x + page * tab_w
        box(x, tab_y, tab_w, tab_h, (39, 46, 43))
        box(x+1, tab_y+1, tab_w-2, tab_h-2, (28, 35, 31))
        box(x+1, tab_y+1, tab_w-2, tab_h-2, (52, 65, 50), 50 + page)
        box(x+1, tab_y+tab_h-4, tab_w-2, 3, lime, 50 + page)
        width = font.getbbox(label)[2] * 2
        text(x + (tab_w-width)//2, tab_y+20, label, ink, 2)

    card_x, card_y, card_width, card_height, card_step, _ = SHELF_CARDS
    for index, (name, tint, detail) in enumerate(FILMS):
        page_mask = 50 + (index // 4)
        col = index % 4
        x = card_x + card_step * col
        box(x, card_y, card_width, card_height, (39, 46, 43), page_mask)
        box(x, card_y, card_width, card_height, lime, index)
        box(x+2, card_y+2, card_width-4, card_height-4, (28, 35, 31), index)
        text(x+12, 134, f"{index+1:02}", pale, 2, page_mask)
        box(x+49, 172, 54, 120, (12, 15, 14), page_mask)
        box(x+51, 179, 50, 106, (58, 63, 59), page_mask)
        box(x+49, 201, 54, 65, tint, page_mask)
        box(x+54, 201, 7, 65, tuple(round(c*0.72) for c in tint), page_mask)
        box(x+55, 190, 42, 3, (119, 127, 119), page_mask)
        box(x+55, 271, 42, 3, (119, 127, 119), page_mask)
        box(x+65, 164, 22, 8, (84, 92, 86), page_mask)
        text(x+63, 227, f"{index+1:02}", (17, 21, 20), 2, page_mask)
        text(x+12, 316, name, ink, 2, page_mask)
        text(x+12, 346, detail, pale, 1, page_mask)
        box(x+12, 362, 128, 3, tint, 60 + index)

    # Bottom-left Grain pill (cursor = 12, masks 44=OFF, 45=FINE, 46=MED, 47=HIGH)
    x, y, w, h = PANEL_GRAIN
    box(x, y, w, h, (39, 46, 43))
    box(x, y, w, h, lime, 12)
    box(x+2, y+2, w-4, h-4, (28, 35, 31), 12)
    text(x+12, y+12, "Grain", ink, 2)
    text(x+144, y+12, "OFF", pale, 2, 44)
    text(x+132, y+12, "FINE", lime, 2, 45)
    text(x+144, y+12, "MED", lime, 2, 46)
    text(x+132, y+12, "HIGH", (233, 172, 76), 2, 47)

    # Bottom-center Date Stamp pill (cursor = 13, masks 48=OFF, 49=ON)
    dx, dy, dw, dh = PANEL_DATE
    box(dx, dy, dw, dh, (39, 46, 43))
    box(dx, dy, dw, dh, lime, 13)
    box(dx+2, dy+2, dw-4, dh-4, (28, 35, 31), 13)
    text(dx+12, dy+12, "Date", ink, 2)
    text(dx+144, dy+12, "OFF", pale, 2, 48)
    text(dx+156, dy+12, "ON", (233, 172, 76), 2, 49)

    # Bottom-right Roll + Live 2-digit shot counter pill (cursor = 14)
    # Masks: 20..29 tens digit, 30..39 ones digit, 40..43 suffix (/INF, /12, /24, /36)
    rx, ry, rw, rh = PANEL_ROLL
    box(rx, ry, rw, rh, (39, 46, 43))
    box(rx, ry, rw, rh, lime, 14)
    box(rx+2, ry+2, rw-4, rh-4, (28, 35, 31), 14)
    text(rx+12, ry+12, "Roll", ink, 2)
    for d in range(10):
        text(rx+98, ry+12, str(d), lime, 2, 20 + d)
        text(rx+112, ry+12, str(d), lime, 2, 30 + d)
    text(rx+128, ry+12, "/INF", pale, 2, 40)
    text(rx+128, ry+12, "/12", lime, 2, 41)
    text(rx+128, ry+12, "/24", lime, 2, 42)
    text(rx+128, ry+12, "/36", lime, 2, 43)

    text(32, 451, "SWIPE TO BROWSE", pale, 2)
    text(350, 451, "TAP FOCUSED FILM / OK TO LOAD", ink, 2)
    return boxes


def encode_geometry(boxes):
    # Integer LCD coordinates are their own indices. Motion can translate a card
    # before looking up its native float coordinate, without software float math.
    palette_index = {color: i for i, color in enumerate(sorted({color for _, color, _ in boxes}))}
    coordinates = struct.pack("<721f", *range(721))
    palette = b"".join(bytes(color) for color in palette_index)
    records = b"".join(
        struct.pack("<2B4H", mask, palette_index[color], *quad)
        for mask, color, quad in boxes
    )
    header = struct.pack("<4I", len(boxes), 16, 16+len(coordinates), 16+len(coordinates)+len(palette))
    return header + coordinates + palette + records


def compile_assembly(source, *, layout=b""):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)
        (path/"shelf-rectangles.bin").write_bytes(layout)
        subprocess.run([
            "clang", "--target=armv5te-none-eabi", "-x", "assembler", "-c", "-", "-o", "shelf.o",
        ], input=source, text=True, cwd=path, check=True)
        elf = (path/"shelf.o").read_bytes()
    assert elf[:6] == b"\x7fELF\x01\x01"
    offset = struct.unpack_from("<I", elf, 32)[0]
    stride, count, names = struct.unpack_from("<HHH", elf, 46)
    sections = [struct.unpack_from("<10I", elf, offset+i*stride) for i in range(count)]
    assert not any(section[1] in (4, 9) and section[5] for section in sections)
    strings = sections[names][4]
    text = next(section for section in sections if elf.startswith(b".text\0", strings+section[0]))
    return elf[text[4]:text[4]+text[5]]


def compile_shelf(layout=b"", *, card_constants=None):
    source = (HERE/"shelf.s").read_text()
    if card_constants is not None:
        constants = {"CARD_ASSET": 1, **card_constants}
        definitions = "".join(f".set {name}, {value:#x}\n" for name, value in constants.items())
        stage = "STAGE_UI" in card_constants
        source = definitions + source + (HERE/("stage-load.s" if stage else "sd-loader.s")).read_text() + (HERE/"shelf-input.s").read_text()
        if stage:
            source += (HERE/"stage-paint.s").read_text()
    return compile_assembly(source, layout=layout)


def compile_quartz_date():
    return compile_assembly((HERE/"quartz-date.s").read_text())


def compile_lut_engine(quartz_scratch_offset, hud_prog_addr=0):
    definitions = (
        f".set QUARTZ_SCRATCH_OFFSET, {quartz_scratch_offset:#x}\n"
        f".set HUD_PROGRESS_FN, {hud_prog_addr:#x}\n"
    )
    return compile_assembly(definitions + (HERE/"lut-engine.s").read_text())


def compile_mfilm_ext(recipes_offset, quartz_addr=0, quartz_scratch_offset=0, lut_addr=0, rew_base=0, stage=False):
    definitions = (
        f".set SHELF_RECIPES, {recipes_offset:#x}\n"
        f".set PANEL_TAIL_FROM_SETTINGS, {ALLOCATED - 0x3200:#x}\n"
        f".set QUARTZ_STAMP_ADDR, {quartz_addr:#x}\n"
        f".set QUARTZ_SCRATCH_OFFSET, {quartz_scratch_offset:#x}\n"
        f".set LUT_APPLY_ADDR, {lut_addr:#x}\n"
        f".set REW_LOAD_ROLLS, {(rew_base | 1) if rew_base else 0:#x}\n"
        f".set REW_SAVE_ROLLS, {((rew_base + 2) | 1) if rew_base else 0:#x}\n"
    )
    return compile_assembly((".set STAGE_UI,1\n" if stage else "") + definitions + (HERE/"mfilm-ext.s").read_text())


def expected_boxes(boxes, cursor, style, grain, roll=0, shots=0, page=None, date_stamp=0):
    if page is None:
        page = cursor // 4 if cursor <= 11 else style // 4
    page = page if 0 <= page <= 2 else 0
    active_masks = {
        255,
        cursor,
        50 + page,
        72 + style,
        44 + (grain & 3),
        48 + (date_stamp & 1),
        40 + (roll & 3),
        20 + (shots // 10),
        30 + (shots % 10),
    }
    if (style // 4) == page:
        active_masks.add(60 + style)
    return [(color, coords) for mask, color, coords in boxes if mask in active_masks]


def render_rectangles(rectangles):
    image = Image.new("RGB", (WIDTH, HEIGHT))
    painter = ImageDraw.Draw(image)
    for color, (x, y, w, h) in rectangles:
        painter.rectangle((x, y, x+w-1, y+h-1), fill=color[:3])
    return image


def verify(decoded, program, boxes, *, card_model=None):
    if card_model is None:
        assert hashlib.sha256(decoded).hexdigest() == TEMPLATE_HASH
    camera, call = open_camera(decoded, entry_points(packaged=True), packaged=True, decoded_image=decoded)
    heap_size = card_model.heap_size if card_model else ALLOCATED
    constructor(camera, call, heap_size, canary_size=heap_size)
    verify_ui_setting_roundtrip(camera, call)
    path_move, draw = 0x40039000, 0x40039010
    write(camera, 0x8092c9c8, "<I", path_move|1)
    write(camera, 0x8092c978, "<I", draw|1)
    if card_model:
        write(camera, WIDGET, "<I", FILM_DISPLAY_VTABLE)
    else:
        camera.mem_write(PROGRAM, program)
        rounded_size = (len(program)+0xfff) & ~0xfff
        camera.mem_protect(PROGRAM, rounded_size, UC_PROT_READ | UC_PROT_EXEC)
        camera.mem_write(VTABLE, bytes(camera.mem_read(FILM_DISPLAY_VTABLE, 0x234)))
        assert read(camera, VTABLE+DRAW_SLOT, "<I") == (0x278516+RUNTIME_DELTA+1,)
        assert read(camera, VTABLE+FULL_WIDTH_SLOT, "<I") == (0x279b1a+RUNTIME_DELTA+1,)
        write(camera, VTABLE+DRAW_SLOT, "<I", PROGRAM|1)
        write(camera, VTABLE+FULL_WIDTH_SLOT, "<I", (PROGRAM+4)|1)
        write(camera, WIDGET, "<I", VTABLE)

    hooks = {
        0x311fa4+RUNTIME_DELTA: "new paint",
        0x311f84+RUNTIME_DELTA: "new path",
        0x311f8c+RUNTIME_DELTA: "free path",
        0x311f9c+RUNTIME_DELTA: "free paint",
        0x311f74+RUNTIME_DELTA: "use paint",
        0x311f54+RUNTIME_DELTA: "set paint values",
        0x311f5c+RUNTIME_DELTA: "paint parameter",
        0x311f94+RUNTIME_DELTA: "set float",
        0x311a7c+RUNTIME_DELTA: "set vector",
        0x2760d8+RUNTIME_DELTA: "set mode",
        0x34de5e+RUNTIME_DELTA: "display service",
        0x34e176+RUNTIME_DELTA: "prepare window",
        0x34e1d6+RUNTIME_DELTA: "damage bounds",
        0x27663c+RUNTIME_DELTA: "native rows",
        0x2764d2+RUNTIME_DELTA: "native controls",
        0x27980c+RUNTIME_DELTA: "native row details",
        0x34dfa2+RUNTIME_DELTA: "redraw completion",
        0x31dd18+RUNTIME_DELTA: "display extent",
        0x34ea84+RUNTIME_DELTA: "screen state",
        0x34f3fa+RUNTIME_DELTA: "screen state",
        0x34f3fe+RUNTIME_DELTA: "screen state",
        0x277718+RUNTIME_DELTA: "stock ok",
        0x2777e0+RUNTIME_DELTA: "stock left",
        0x277818+RUNTIME_DELTA: "stock right",
        0x277af8+RUNTIME_DELTA: "stock touch",
        0x331d66+RUNTIME_DELTA: "slide run",
        0x000138+RUNTIME_DELTA: "dcache clean",
        path_move: "path coordinates",
        draw: "draw",
    }
    stage_model = getattr(card_model, "stage_ui", False)
    colors = {}
    paths = {}
    rectangles = []
    redraw = []
    live_paints, live_paths = set(), set()
    next_handle = 0x100
    selected_paint = None

    def dispatch(cpu, address, _size, _user_data):
        nonlocal next_handle, selected_paint
        a, b, c, d = [cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        name = hooks[address]
        if name == "new paint" or name == "new path":
            next_handle += 1
            (live_paints if name == "new paint" else live_paths).add(next_handle)
            cpu.reg_write(UC_ARM_REG_R0, next_handle)
        elif name == "free path":
            live_paths.remove(a)
            paths.pop(a, None)
        elif name == "free paint":
            live_paints.remove(a)
        elif name == "set paint values":
            assert a in live_paints and b == 0x1a01 and c == 4
            colors[a] = tuple(round(255*channel) for channel in read(cpu, d, "<4f"))
        elif name == "use paint":
            assert a in live_paints and b == 2
            selected_paint = a
        elif name == "path coordinates":
            assert a in live_paths
            height, = read(cpu, cpu.reg_read(UC_ARM_REG_SP), "<f")
            paths.setdefault(a, []).append((*struct.unpack("<3f", struct.pack("<3I", b, c, d)), height))
        elif name == "draw":
            assert a in live_paths and selected_paint in live_paints and b == 2
            rectangles.extend((colors[selected_paint], rect) for rect in paths[a])
        elif name == "display service":
            cpu.reg_write(UC_ARM_REG_R0, 0x40039800)
        elif name == "screen state":
            cpu.reg_write(UC_ARM_REG_R0, 0)
        elif name == "damage bounds":
            redraw.append(read(cpu, b, "<4H"))
        elif name == "redraw completion":
            redraw.append("completed")
            if stage_model:
                card_model.present(rectangles)
                rectangles.clear()
        elif card_model and name in ("native rows", "native controls", "native row details", "stock ok", "stock left", "stock right", "stock touch", "dcache clean"):
            redraw.append(name)
        elif card_model and name == "slide run":
            redraw.append((read(cpu, a+4, "<H")[0], read(cpu, a+12, "<H")[0], read(cpu, a+0x24, "<I")[0]))
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for address in hooks:
        camera.hook_add(UC_HOOK_CODE, dispatch, begin=address, end=address)
    paint_updates = 0

    def count_fill_updates(_cpu, _address, _size, _data):
        nonlocal paint_updates
        paint_updates += 1

    fill_color = 0x3649f4 + RUNTIME_DELTA
    camera.hook_add(UC_HOOK_CODE, count_fill_updates, begin=fill_color, end=fill_color)
    table, = read(camera, WIDGET, "<I")

    def callback(offset):
        target, = read(camera, table+offset, "<I")
        return (target & ~1)-RUNTIME_DELTA

    tail = read(camera, 0x8092e988, "<I")[0] + ALLOCATED
    if stage_model:
        return card_model.run(camera, call, callback, tail, live_paths, live_paints)

    if card_model:
        def verify_fallback():
            assert call(callback(FULL_WIDTH_SLOT), WIDGET) == 0
            redraw.clear()
            rectangles.clear()
            call(0x39b864, WIDGET)
            assert redraw[:2] == [(134, 0, WIDTH, HEIGHT), "native rows"] and not rectangles, redraw
            redraw.clear()
            call(callback(0x124), WIDGET)
            assert redraw == ["stock ok"], redraw
            redraw.clear()
            call(callback(0x12c), WIDGET)
            assert redraw == ["stock right"], redraw
            redraw.clear()
            call(callback(0x168), WIDGET, 0, 1, 0)
            assert redraw == ["stock touch"], redraw

        card_model.verify_io(camera, call, WIDGET, verify_fallback)
        for node, cursor in ((329, 0), (330, 0), (331, 1), (FILM_NODE, 15), (FILM_NODE, 255)):
            write(camera, WIDGET+0x38, "<H", node)
            write(camera, tail+5, "<B", cursor)
            verify_fallback()
    else:
        entry = callback(DRAW_SLOT)
        for node, cursor in ((329, 0), (330, 0), (331, 1), (FILM_NODE, 15), (FILM_NODE, 255)):
            write(camera, WIDGET+0x38, "<H", node)
            write(camera, WIDGET+0x274, "<B", cursor)
            assert call(entry, WIDGET) == 0 and not rectangles

    scenes = []
    write(camera, WIDGET+0x38, "<H", FILM_NODE)
    if card_model:
        write(camera, tail+5, "<B", 0)
        write(camera, tail+7, "<B", 0)
    else:
        write(camera, WIDGET+0x274, "<B", 0)
    write(camera, 0x8092c978, "<I", 0)
    if card_model:
        verify_fallback()
    else:
        assert call(entry, WIDGET) == 0 and not rectangles
    write(camera, 0x8092c978, "<I", draw|1)

    settings = read(camera, 0x8092e988, "<I")[0] + 0x3200
    sample_states = (
        (0, 0, 0, 0, 0, 0, 0),    # Page 1: Original, Grain OFF, Date OFF, 00/INF
        (3, 3, 2, 3, 14, 0, 1),   # Page 1: Kodak Warm, Grain MED, Date ON, 14/36
        (6, 6, 3, 2, 18, 1, 1),   # Page 2: Tri-X 400 B&W, Grain HIGH, Date ON, 18/24
        (9, 6, 1, 1, 7, 2, 1),    # Page 3: Gold focused, Tri-X loaded from Page 2
    )
    for cursor, style, grain, roll, shots, page, date_stamp in sample_states:
        paint_updates = 0
        write(camera, settings+0, "<B", style)
        write(camera, settings+1, "<B", grain)
        write(camera, settings+3, "<B", roll)
        write(camera, settings+20, "<B", shots)
        write(camera, settings+22, "<B", date_stamp)
        if card_model:
            write(camera, tail+5, "<B", cursor)
            write(camera, tail+7, "<B", page)
        else:
            write(camera, WIDGET+0x274, "<B", cursor)
        rectangles.clear()
        redraw.clear()
        if card_model:
            call(0x39b864, WIDGET)
        else:
            call(0x2767f8, WIDGET)
        assert redraw == [(0, 0, WIDTH, HEIGHT), "completed"], redraw
        expected = expected_boxes(boxes, cursor, style, grain, roll, shots, page, date_stamp)
        assert rectangles == expected and not live_paints and not live_paths
        batches = sum(1 for _ in itertools.groupby(expected, key=lambda rect: rect[0]))
        assert paint_updates == batches, ("native fill-color changes", paint_updates, batches)
        if card_model:
            card_model.paint_counts.append((len(expected), paint_updates))
        image = render_rectangles(rectangles)
        assert image.getpixel((32, 40)) == (197, 221, 142), "Panel title marker must be at the top of the J5 LCD"
        scenes.append(image)
    if card_model:
        verify_card_input(camera, call, callback, tail, boxes, redraw, rectangles, card_model)
    return scenes


def verify_card_input(camera, call, callback, tail, boxes, redraw, rectangles, card_model):
    cases = card_model.input_cases
    settings = read(camera, 0x8092e988, "<I")[0] + 0x3200
    assert call(callback(FULL_WIDTH_SLOT), WIDGET) == 1
    write(camera, settings+0, "<B", 0)
    write(camera, settings+1, "<B", 0)
    write(camera, settings+3, "<B", 0)
    write(camera, settings+20, "<B", 0)
    write(camera, settings+22, "<B", 0)
    write(camera, tail+5, "<B", 0)
    write(camera, tail+7, "<B", 0)

    def check_transition(expected, offsets):
        frames = []
        for dx, dy in offsets:
            frame = []
            for color, (x, y, w, h) in expected:
                move_x = dx if 164 <= y < 302 else 0
                move_y = dy if 121 <= y < 374 else 0
                frame.append((color, (x + move_x, y + move_y, w, h)))
            frames.extend(frame)
        assert redraw == [(0, 0, WIDTH, HEIGHT), "completed"] * len(offsets), ("presented frames", redraw)
        assert rectangles == frames, "a switched frame must settle onto the original card coordinates"

    def motion(old, old_page, new, new_page):
        if old_page != new_page:
            sign = 1 if new_page > old_page else -1
            return [(0, sign * 10), (0, sign * 3), (0, 0)]
        if old < 12 and new < 12 and old != new:
            sign = 1 if new > old else -1
            return [(sign * 16, 0), (sign * 4, 0), (0, 0)]
        return [(0, 0)]

    # Dial smoothly traverses all 15 items (0..11 films across 3 pages, 12 Grain, 13 Date, 14 Roll) and wraps.
    for nav_event, selected, exp_page in (
        (0x0d, 1, 0), (0x0d, 2, 0), (0x0d, 3, 0),
        (0x0d, 4, 1), (0x0d, 5, 1), (0x0d, 6, 1), (0x0d, 7, 1),
        (0x0d, 8, 2), (0x0d, 9, 2), (0x0d, 10, 2), (0x0d, 11, 2),
        (0x0d, 12, 2), (0x0d, 13, 2), (0x0d, 14, 2),
        (0x0d, 0, 0), (0x0c, 14, 0), (0x0c, 13, 0), (0x0c, 12, 0), (0x0c, 11, 2),
    ):
        redraw.clear()
        rectangles.clear()
        old, = read(camera, tail+5, "<B")
        old_page, = read(camera, tail+7, "<B")
        call(0x39b9be, WIDGET, nav_event, 1)
        assert read(camera, tail+5, "<B") == (selected,)
        assert read(camera, tail+7, "<B") == (exp_page,)
        check_transition(expected_boxes(boxes, selected, 0, 0, page=exp_page), motion(old, old_page, selected, exp_page))
    cases.append("dial traverses 12 films across 3 pages plus Grain, Date, and Roll and wraps cleanly")

    # Apply Page-3 film (cursor=11 Ektar 100) via OK, verify STATE.BIN J5R2 and shot reset.
    write(camera, settings+20, "<B", 15)
    redraw.clear()
    rectangles.clear()
    call(callback(0x124), WIDGET)
    assert read(camera, settings+0, "<B") == (11,) and read(camera, settings+20, "<B") == (0,)
    assert card_model.state_bytes == b"J5R2\x0b\x00\x00\x00\x00" + bytes([11 ^ 0x5a, 0, 0])
    assert redraw == [(0, 0, WIDTH, HEIGHT), "completed"]

    touch_event = 0x4003b000

    def contact(phase, x, y, fingers=1):
        write(camera, touch_event+4, "<I", phase)
        write(camera, touch_event+0x24, "<2i", x, y)
        write(camera, touch_event+0x44, "<I", fingers)
        saved_r6 = camera.reg_read(UC_ARM_REG_R6)
        call(callback(0x168), WIDGET, 0, 1, touch_event)
        assert camera.reg_read(UC_ARM_REG_R6) == saved_r6

    # Each tab is a separate target on both down and up.
    px, py, tab_w, ph = PANEL_TABS
    tab_y = py + ph // 2
    before = card_model.state_bytes

    def tap_tab(page, cursor, *, offset=64):
        x = px + page * tab_w + offset
        old_page, = read(camera, tail + 7, "<B")
        redraw.clear()
        rectangles.clear()
        contact(1, x, tab_y)
        contact(3, x, tab_y + 1)
        contact(2, x, tab_y, fingers=0)
        assert read(camera, tail + 7, "<B") == (page,), ("direct tab", page)
        assert read(camera, tail + 5, "<B") == (cursor,)
        assert read(camera, settings, "<B") == (11,) and card_model.state_bytes == before
        if old_page != page:
            check_transition(expected_boxes(boxes, cursor, 11, 0, page=page), motion(0, old_page, cursor, page))
        else:
            assert not redraw and not rectangles

    tap_tab(0, 0, offset=0)
    tap_tab(2, 11, offset=127)
    tap_tab(2, 11)
    for start_x, end_x in ((px+127, px+128), (px+128, px+256), (px+384, px+384), (px-1, px-1)):
        contact(1, start_x, tab_y)
        contact(2, end_x, tab_y, fingers=0)
        assert read(camera, tail+7, "<B") == (2,) and not redraw
    tap_tab(1, 4, offset=0)
    call(0x39b9be, WIDGET, 0x0d, 1)
    tap_tab(1, 5)
    assert read(camera, settings+20, "<B") == (0,)
    cases.append("three direct tabs, both edges, cross-tab release rejected, active film and count preserved")

    # Simulate the full touch stream, including noisy moves and releases without a finger.
    write(camera, settings+20, "<B", 7)
    def check_focus(cursor, page):
        assert read(camera, tail+5, "<3B") == (cursor, 1, page)
        assert read(camera, settings, "<B") == (11,) and read(camera, settings+20, "<B") == (7,)
        assert card_model.state_bytes == before

    def swipe(dx, dy):
        contact(1, 300, 245)
        contact(3, 300+dx, 245+dy)
        contact(2, 300+dx, 245+dy, fingers=0)

    def capture_motion(expected, offsets):
        check_transition(expected, offsets)
        for i in range(len(offsets)):
            card_model.motion_frames.append(render_rectangles(rectangles[i*len(expected):(i+1)*len(expected)]))
        rectangles.clear()
        redraw.clear()

    rectangles.clear()
    redraw.clear()
    old = expected_boxes(boxes, 5, 11, 0, shots=7, page=1)
    call(callback(DRAW_SLOT), WIDGET)
    assert rectangles == old
    card_model.motion_frames = [render_rectangles(rectangles)]
    rectangles.clear()
    contact(1, 300, 245)
    contact(3, 278, 245)
    capture_motion(old, [(-4, 0)])
    contact(3, 276, 245)
    assert not redraw and not rectangles
    contact(3, 226, 245)
    capture_motion(old, [(-16, 0)])
    check_focus(5, 1)
    contact(2, 226, 245, fingers=0)
    capture_motion(expected_boxes(boxes, 6, 11, 0, shots=7, page=1), [(16, 0), (4, 0), (0, 0)])
    check_focus(6, 1)
    # A vertical gesture loads the destination shelf for browsing only.
    swipe(2, -85)
    check_focus(11, 2)
    swipe(-90, 1)              # end stop
    check_focus(11, 2)
    swipe(0, 85)
    check_focus(4, 1)
    swipe(80, 75)              # ambiguous diagonal
    check_focus(4, 1)
    # A new contact may arrive after the device dropped the preceding release.
    contact(1, 300, 245)
    contact(3, 240, 245)
    contact(1, 300, 245)
    assert read(camera, settings+52, "<I") == (0,), "new contact must reset drag feedback"
    contact(2, 380, 245, fingers=0)  # release alone can complete a swipe
    check_focus(3, 0)
    swipe(0, -85)
    check_focus(4, 1)
    contact(1, 300, 245)
    contact(3, 240, 245)
    contact(3, 240, 245, fingers=3)
    contact(2, 240, 245, fingers=0)
    check_focus(4, 1)
    assert read(camera, settings+52, "<I") == (0,)
    for ending in (2, 4, 5):   # out-and-back and two native cancellation phases
        contact(1, 300, 245)
        contact(3, 330, 245)
        contact(ending, 300, 245, fingers=0)
        check_focus(4, 1)
        assert read(camera, settings+52, "<I") == (0,)
    # A two-finger Home returns to the loaded film. Its trailing release cannot load anything.
    contact(1, 300, 245)
    contact(3, 300, 245, fingers=2)
    contact(2, 300, 245, fingers=1)
    check_focus(4, 1)
    contact(2, 300, 245, fingers=0)
    check_focus(11, 2)
    contact(2, 300, 245, fingers=0)
    check_focus(11, 2)
    swipe(0, 90)
    check_focus(4, 1)
    swipe(-80, 0)
    check_focus(5, 1)
    write(camera, settings+20, "<B", 0)
    cases.append("touch drag, settled frames, swipe boundaries, diagonal/cancel and two-finger Home preserve the roll")

    # Tap Page-2 card (Tri-X 400 -> style 6), cycle Grain (FINE -> MED -> HIGH), Date ON, Roll 12.
    x, y, width, height, step, _ = SHELF_CARDS
    redraw.clear()
    contact(1, x + 2*step + width//2, y + height//2)
    contact(2, x + 2*step + width//2, y + height//2)
    assert read(camera, settings, "<B") == (11,), "first tap only browses"
    assert read(camera, tail+5, "<B") == (6,) and card_model.state_bytes == before
    redraw.clear()
    contact(1, x + 2*step + width//2, y + height//2)
    contact(2, x + 2*step + width//2, y + height//2)
    assert read(camera, settings+0, "<B") == (6,) and redraw == [(0, 0, WIDTH, HEIGHT), "completed"]

    gx, gy, gw, gh = PANEL_GRAIN
    for exp_grain in (1, 2, 3):
        redraw.clear()
        contact(1, gx + gw//2, gy + gh//2)
        contact(2, gx + gw//2, gy + gh//2, fingers=0)
        assert read(camera, settings+1, "<B") == (exp_grain,) and redraw == [(0, 0, WIDTH, HEIGHT), "completed"]

    dx, dy, dw, dh = PANEL_DATE
    redraw.clear()
    contact(1, dx + dw//2, dy + dh//2)
    contact(2, dx + dw//2, dy + dh//2, fingers=0)
    assert read(camera, settings+22, "<B") == (1,) and redraw == [(0, 0, WIDTH, HEIGHT), "completed"]

    rx, ry, rw, rh = PANEL_ROLL
    redraw.clear()
    contact(1, rx + rw//2, ry + rh//2)
    contact(2, rx + rw//2, ry + rh//2, fingers=0)
    assert read(camera, settings+3, "<B") == (1,) and read(camera, settings+20, "<B") == (0,)
    cases.append("tap Page-2 film card, 4-level Grain, Date Stamp, and Roll persist J5R2")

    rect_buf = 0x4003b100
    slide_obj = 0x4003b140
    slide_hook = card_model.slide_hook
    write(camera, rect_buf, "<4H", 134, 0, WIDTH, HEIGHT)
    redraw.clear()
    call(slide_hook, 0x40039800, rect_buf)
    assert redraw == [(0, 0, WIDTH, HEIGHT)], redraw
    camera.mem_write(slide_obj, bytes(0x30))
    write(camera, slide_obj+4, "<4H", 148, 0, WIDTH, HEIGHT)
    write(camera, slide_obj+12, "<4H", 134, 0, WIDTH, HEIGHT)
    write(camera, slide_obj+0x24, "<I", 148)
    redraw.clear()
    call(slide_hook+2, slide_obj)
    assert redraw == [(0, 0, 0)], redraw
    redraw.clear()
    call(callback(0x128), WIDGET)
    assert redraw == ["stock left"] and read(camera, tail+6, "<B") == (0,)
    cases.append("slide-in hooks clear 148px/134px left sidebar and restore on exit")

    # Simulate reboot: clear RAM settings, restore J5R2 (style=6, grain=3, roll=1, shots=2, date=1).
    card_model.state_bytes = b"J5R2\x06\x03\x01\x02\x01" + bytes([6 ^ 3 ^ 1 ^ 2 ^ 1 ^ 0x5a, 0, 0])
    write(camera, settings+0, "<B", 0)
    write(camera, settings+1, "<B", 0)
    write(camera, settings+3, "<B", 0)
    write(camera, settings+20, "<B", 0)
    write(camera, settings+22, "<B", 0)
    call(callback(0x110), WIDGET)
    assert read(camera, settings+0, "<B") == (6,)
    assert read(camera, settings+1, "<B") == (3,)
    assert read(camera, settings+3, "<B") == (1,)
    assert read(camera, settings+20, "<B") == (2,)
    assert read(camera, settings+22, "<B") == (1,)
    assert read(camera, tail+5, "<B") == (6,) and read(camera, tail+7, "<B") == (1,)
    cases.append("reboot restores the selected film, grain, date, roll and shots from J5R2")

    card_model.verify_mfilm_capture(camera, call, settings, redraw, 0x40200000, 0x4003b200, 0x4003b240)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("decoded_template", type=Path, help="Studio 1.3 Firmware.template")
    parser.add_argument("preview", type=Path, help="Output contact sheet")
    args = parser.parse_args()
    boxes = shelf_geometry(panel=True)
    program = compile_shelf(encode_geometry(boxes))
    images = verify(args.decoded_template.read_bytes(), program, boxes)
    comparison = Image.new("RGB", (2*WIDTH+12, 2*HEIGHT+12), (9, 12, 11))
    for i, image in enumerate(images):
        comparison.paste(image, (i%2*(WIDTH+12), i//2*(HEIGHT+12)))
    comparison.save(args.preview)
    print(f"Four three-page panel states, excluded cases and native Display callbacks passed. "
          f"{len(program)} bytes of code and drawing data. LCD output is modeled.")


if __name__ == "__main__":
    main()
