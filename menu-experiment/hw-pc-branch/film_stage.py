"""Build the J5 carousel from M-Film's 720×480 shelf and label renderer."""

import struct
import subprocess
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
UPSTREAM = "cf36cfcfda90f1707e58170533bc5f2714a5f944"
STEPS = 8
POSES = 25  # four films, including eight intervals per change
FRAME_COUNT = 3 * POSES


def render_sources(source, output):
    revision = subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"], text=True).strip()
    if revision != UPSTREAM:
        raise ValueError(f"M-Film renderer requires {UPSTREAM}, got {revision}")
    output.mkdir(parents=True, exist_ok=True)
    sim = source / "ml-dev/filmos/sim"
    subprocess.run(["make", "out/FOSFONT.BIN", "out/FOSFILMS.BIN"], cwd=sim, check=True)
    obj, exe = output / "sim.o", output / "export"
    subprocess.run(["clang", "-O2", "-Dmain=sim_main", "-c", "sim.c", "-o", obj], cwd=sim, check=True)
    modules = ["gfx", "film", "ui", "pages", "hud", "print", "dark", "dev", "lab", "looks", "jpeg"]
    subprocess.run(
        [
            "clang",
            "-O2",
            "-I..",
            HERE / "stage-export.c",
            obj,
            "port_files.c",
            "fonts.c",
            "films.c",
            *(f"../fos_{name}.c" for name in modules),
            "-lm",
            "-o",
            exe,
        ],
        cwd=sim,
        check=True,
    )
    subprocess.run([exe, output], cwd=sim, check=True)


def rectangle_runs(pixels):
    """Join identical horizontal runs vertically. Background index zero is implicit."""
    rects = defaultdict(list)
    active = {}
    for y, row in enumerate(pixels):
        changes = np.flatnonzero(row[1:] != row[:-1]) + 1
        starts = np.r_[0, changes]
        ends = np.r_[changes, len(row)]
        pending = {}
        for x, end, color in zip(starts.tolist(), ends.tolist(), row[starts].tolist()):
            if color:
                key = color, x, end - x
                pending[key] = active.pop(key, y)
        for (color, x, w), top in active.items():
            rects[color].append((x, top, w, y - top))
        active = pending
    for (color, x, w), top in active.items():
        rects[color].append((x, top, w, len(pixels) - top))
    return rects


def stage_images(folder):
    raw = np.fromfile(folder / "palette.bin", dtype="<u4")
    colors = np.stack([(raw >> n) & 255 for n in (16, 8, 0)], axis=-1).astype("u1")
    for i in range(FRAME_COUNT):
        pixels = np.fromfile(folder / f"{i:02}.idx", dtype="u1").reshape(480, 720)
        yield Image.fromarray(colors[pixels])


def backdrop_boxes(background):
    tiny = np.asarray(background.resize((90, 80), Image.Resampling.BOX)).mean(axis=2)
    levels = np.maximum(1, np.rint(tiny / 2)).astype("u1")
    boxes = [(255, (*BLACK, 255), (0, 0, 720, 480))]
    for level, rects in rectangle_runs(levels).items():
        color = (level * 2,) * 3 + (255,)
        boxes.extend((255, color, (x * 8, y * 6, w * 8, h * 6)) for x, y, w, h in rects)
    return boxes


def compact_stage(image, background, settled):
    # The name, controls and focused label retain their native-resolution contours.
    bands = [(0, 0, 720, 68, 1)]
    if settled:
        bands.extend([(0, 68, 288, 300, 2), (288, 68, 480, 300, 1), (480, 68, 720, 300, 2)])
    else:
        bands.append((0, 68, 720, 300, 2))
    bands.append((0, 300, 720, 480, 1))
    boxes = []
    for x0, y0, x1, y1, scale in bands:
        crop = (x0, y0, x1, y1)
        part = image.crop(crop)
        if scale == 2:
            part = part.resize(((x1 - x0) // 2, (y1 - y0) // 2), Image.Resampling.BOX)
        elif y0 == 68:
            part = part.filter(ImageFilter.GaussianBlur(0.45))
        # Train on the ink and label colors, not on the millions of dark stage pixels.
        pix = np.array(part)
        lum = pix.max(axis=2)
        ink = pix[lum > 34]
        n = 112 if y0 == 68 else 32
        sample = np.resize(ink, (max(1, len(ink) // 128), 128, 3))
        q = Image.fromarray(sample).quantize(colors=n, dither=Image.Dither.NONE)
        pal = np.array(q.getpalette(), dtype="u1").reshape(-1, 3)[:n]
        grays = np.array([(v, v, v) for v in (4, 8, 12, 16, 20, 24, 28, 32)], dtype="u1")
        entries = np.vstack((grays, pal))
        pal_image = Image.new("P", (1, 1))
        pal_image.putpalette(np.resize(entries, (256, 3)).tobytes())
        raw = np.array(part.quantize(palette=pal_image, dither=Image.Dither.NONE)) % len(entries)
        # Replace ordered dither on the black stage with broad, quiet tonal steps.
        neutral = pix.max(axis=2).astype("i2") - pix.min(axis=2) < 5
        dark = neutral & (lum < 35)
        reference = np.asarray(background.crop(crop).resize(part.size, Image.Resampling.BOX))
        backdrop = (np.abs(pix.astype("i2") - reference.astype("i2")).max(axis=2) <= 5) & dark
        # Non-background black details still occlude the stage lighting.
        raw[dark] = np.minimum(7, (lum[dark].astype("i2") + 2) // 4)
        raw[~backdrop & (raw == 2)] = 1
        raw[backdrop] = 2
        palette = entries.copy()
        raw = np.where(raw == 2, 0, np.where(raw == 0, 2, raw)).astype("u1")
        palette[[0, 2]] = palette[[2, 0]]
        for idx, rects in rectangle_runs(raw).items():
            color = tuple(map(int, palette[idx])) + (255,)
            boxes.extend(
                (255, color, (x0 + x * scale, y0 + y * scale, w * scale, h * scale))
                for x, y, w, h in rects
            )
    return boxes


NAMES = (
    "Original",
    "Fuji Soft",
    "Leica Vivid",
    "Kodak Warm",
    "800T",
    "Velvia 50",
    "Tri-X 400",
    "HP5 Plus",
    "Portra 400",
    "Gold 200",
    "Acros 100",
    "Ektar 100",
)
GRAY = (172, 169, 165)
WHITE = (237, 235, 231)
AMBER = (246, 171, 17)
BLACK = (12, 12, 12)


def overlay(source):
    fonts = source / "ml-dev/filmos/fonts"
    medium = ImageFont.truetype(str(fonts / "Barlow-SemiBold.ttf"), 15)
    bold = ImageFont.truetype(str(fonts / "BarlowCondensed-Bold.ttf"), 19)
    groups = []

    def sprite(mask, x, y, w, h, paint):
        canvas = Image.new("RGBA", (w, h))
        paint(ImageDraw.Draw(canvas))
        a = np.array(canvas)
        # Keep edges crisp on the LCD with three coverage levels.
        rgb = a[:, :, :3].astype(np.int32)
        alpha = ((a[:, :, 3].astype(np.int32) + 42) // 85) * 85
        rgb = (rgb * alpha[:, :, None] + 12 * (255 - alpha[:, :, None])) // 255
        colors, ids = np.unique(rgb.reshape(-1, 3), axis=0, return_inverse=True)
        im = ids.reshape(h, w) + 1
        im[alpha == 0] = 0
        for k, rects in rectangle_runs(im).items():
            c = tuple(map(int, colors[k - 1])) + (255,)
            groups.extend((mask, c, (x + rx, y + ry, rw, rh)) for rx, ry, rw, rh in rects)

    def label(mask, x, y, w, h, s, font, color, right=False):
        sprite(
            mask,
            x,
            y,
            w,
            h,
            lambda d: d.text(
                (w - 1 if right else 0, 0), s, font=font, fill=color, anchor="rt" if right else "lt"
            ),
        )

    for i, s in enumerate(NAMES):
        label(72 + i, 450, 11, 246, 22, "IN CAMERA   " + s, bold, WHITE, True)
    for n, (x, title) in enumerate(((112, "GRAIN"), (282, "DATE"), (452, "ROLL"))):
        for mask, line in ((255, (56, 54, 51)), (12 + n, AMBER)):
            sprite(
                mask,
                x,
                404,
                156,
                32,
                lambda d, c=line: d.rounded_rectangle((0, 0, 155, 31), radius=15, outline=c, width=1),
            )
        label(255, x + 15, 413, 60, 16, title, medium, GRAY)
    for i, s in enumerate(("OFF", "FINE", "MED", "HIGH")):
        label(44 + i, 175, 410, 71, 22, s, bold, WHITE, True)
    for i, s in enumerate(("OFF", "ON")):
        label(48 + i, 350, 410, 66, 22, s, bold, WHITE, True)
    for i in range(10):
        label(20 + i, 512, 410, 12, 22, str(i), bold, AMBER)
        label(30 + i, 523, 410, 12, 22, str(i), bold, AMBER)
    for i, s in enumerate(("/ INF", "/ 12", "/ 24", "/ 36")):
        label(40 + i, 538, 410, 61, 22, s, bold, AMBER)
    return groups


def draw_list(boxes):
    """Each color batch is one OpenVG filled path. Limit contours per GPU submission."""
    from itertools import groupby

    body = bytearray()
    for (mask, c), items in groupby(boxes, key=lambda item: (item[0], item[1])):
        records = []
        for _, _, (x, y, w, h) in items:
            for yy in range(y, y + h, 255):
                for xx in range(x, x + w, 255):
                    records.append(
                        struct.pack("<HHBB", xx, yy, min(255, x + w - xx), min(255, y + h - yy))
                    )
        for start in range(0, len(records), 96):
            block = records[start : start + 96]
            body.extend(struct.pack("<HBBBB", len(block), mask, *c[:3]))
            body.extend(b"".join(block))
    return body


def assemble_atlas(folder, source):
    # Coordinates are exact native OpenVG floats. Atlas contents contain no code or addresses.
    raw = np.fromfile(folder / "palette.bin", dtype="<u4")
    rgb = np.stack([(raw >> shift) & 255 for shift in (16, 8, 0)], axis=-1).astype("u1")
    bg = Image.fromarray(rgb[np.fromfile(folder / "stage.idx", dtype="u1").reshape(480, 720)])
    chunks = [
        draw_list(compact_stage(im, bg, (index % POSES) % STEPS == 0))
        for index, im in enumerate(stage_images(folder))
    ]
    chunks.append(draw_list(overlay(source)))
    chunks.append(draw_list(backdrop_boxes(bg)))
    head = bytearray(b"J5A1" + struct.pack("<721f", *range(721)))
    start = len(head) + 4 * (len(chunks) + 1)
    for chunk in chunks:
        head.extend(struct.pack("<I", start))
        start += len(chunk)
    head.extend(struct.pack("<I", start))
    return bytes(head) + b"".join(chunks)


def rectangles_for(atlas, index, masks, dy=0):
    offset, end = struct.unpack_from("<2I", atlas, 2888 + 4 * index)
    assert 3200 <= offset <= end <= len(atlas)
    rects = []
    while offset < end:
        n, mask, r, g, b = struct.unpack_from("<HBBBB", atlas, offset)
        offset += 6
        assert 0 < n <= 96 and (mask == 255 or mask < 84) and offset + n * 6 <= end
        enabled = mask == 255 or mask in masks
        for x, y, w, h in struct.iter_unpack("<HHBB", atlas[offset : offset + n * 6]):
            assert 0 < w <= 255 and 0 < h <= 255 and x + w <= 720 and y + h <= 480
            if enabled:
                rects.append(((r, g, b, 255), (x, y + (dy if 68 <= y < 286 else 0), w, h)))
        offset += n * 6
    assert offset == end
    return rects
