"""Build the J5 v21 direct-pixel (vgWritePixels) + RAM-resident 3-shelf M-Film firmware."""

import argparse
import hashlib
import json
import struct
import tempfile
import zipfile
from pathlib import Path

import numpy as np
from card_shelf import (
    ASSET_PATH,
    FILMS_PATH,
    MFILM_ARENA,
    ROOT,
    entry_points,
    inspect,
    make_films_asset,
    patch,
    transform,
    verify,
    verify_capture_package,
    verify_cold_boot,
)
from film_stage import UPSTREAM, assemble_atlas, rectangles_for, render_sources
from PIL import Image
from verify_stage import StageModel


def validate_atlas(art):
    assert art[:4] == b"J5A1" and len(art) < 8 * 1024 * 1024
    assert struct.unpack_from("<721f", art, 4) == tuple(range(721))
    offsets = struct.unpack_from("<78I", art, 2888)
    assert offsets[0] == 3200 and offsets[-1] == len(art)
    assert list(offsets) == sorted(offsets)
    for index in range(77):
        assert rectangles_for(art, index, set(range(84)))


def _pack_2bpp_sprite(mask, x0, y0, rgba_patch):
    """Pack a tight-trimmed 2bpp (4-level AA) sprite record (4-byte aligned)."""
    fg = rgba_patch[:, :, 3] >= 128
    if not np.any(fg):
        return b""
    ys, xs = np.nonzero(fg)
    ly0, ly1 = int(ys.min()), int(ys.max()) + 1
    lx0, lx1 = int(xs.min()), int(xs.max()) + 1
    sub = rgba_patch[ly0:ly1, lx0:lx1]
    sfg = sub[:, :, 3] >= 128
    h, w = sub.shape[:2]
    fg_rgb = sub[sfg, :3]
    uniq_rgb = np.unique(fg_rgb, axis=0)
    if len(uniq_rgb) <= 3:
        pal = uniq_rgb
    else:
        # Preserve vibrant accent color (e.g. amber dot/tab) if present alongside grays
        sat = uniq_rgb.max(axis=1).astype(np.int32) - uniq_rgb.min(axis=1).astype(np.int32)
        if sat.max() > 60:
            accent = uniq_rgb[int(np.argmax(sat))]
            non_acc = fg_rgb[(fg_rgb.max(axis=1).astype(np.int32) - fg_rgb.min(axis=1).astype(np.int32)) <= 60]
            if len(non_acc) > 0:
                q = Image.fromarray(non_acc.reshape(1, -1, 3)).quantize(colors=2, dither=Image.Dither.NONE)
                p2 = np.array(q.getpalette(), dtype=np.uint8).reshape(-1, 3)[:2]
                pal = np.vstack([p2, accent.reshape(1, 3)])
            else:
                q = Image.fromarray(fg_rgb.reshape(1, -1, 3)).quantize(colors=3, dither=Image.Dither.NONE)
                pal = np.array(q.getpalette(), dtype=np.uint8).reshape(-1, 3)[:3]
        else:
            q = Image.fromarray(fg_rgb.reshape(1, -1, 3)).quantize(colors=3, dither=Image.Dither.NONE)
            pal = np.array(q.getpalette(), dtype=np.uint8).reshape(-1, 3)[:3]
    if len(pal) < 3:
        pal = np.vstack([pal, np.zeros((3 - len(pal), 3), dtype=np.uint8)])
    diff = np.abs(
        sub[:, :, None, :3].astype(np.int32) - pal[None, None, :, :].astype(np.int32)
    ).sum(axis=-1)
    idx = (np.argmin(diff, axis=-1) + 1).astype(np.uint8)
    idx[~sfg] = 0
    row_bytes = (w + 3) // 4
    packed = np.zeros((h, row_bytes), dtype=np.uint8)
    for k in range(4):
        sl = idx[:, k::4]
        packed[:, : sl.shape[1]] |= sl << (2 * k)
    body = packed.tobytes()
    body += bytes(-len(body) % 4)
    c_words = [0xFF000000 | (int(r) << 16) | (int(g) << 8) | int(b) for r, g, b in pal]
    next_stride = 24 + len(body)
    assert next_stride <= 0xFFFF and row_bytes <= 255
    hdr = struct.pack(
        "<HBBHHHH3I",
        next_stride,
        mask,
        row_bytes,
        x0 + lx0,
        y0 + ly0,
        w,
        h,
        *c_words,
    )
    return hdr + body


def _build_perspective_lut():
    """17-entry M-Film 3D shelf perspective LUT for abs_d = 0..16 (8 bytes/entry)."""
    out = bytearray()
    for d in range(17):
        t = d / 8.0
        if d <= 8:
            dx = int(round(192 * t))
            scale = int(round(256 - 70 * t))
        else:
            dx = int(round(192 + 152 * (d - 8) / 8.0))
            scale = int(round(186 - 54 * ((d - 8) / 8.0)))
        inv_scale = int(round(65536 / scale))
        y_lift = int(round(10 * d / 8.0))
        dim = 0 if d <= 3 else (1 if d <= 11 else 2)
        out.extend(struct.pack("<HHHBB", dx, scale, inv_scale, y_lift, dim))
    assert len(out) == 136
    return bytes(out)


def _reskin_page1_canister(base_rgba, slot):
    """Wrap heritage Fujifilm Classic Neg (slot 1) and Ricoh GR Positive (slot 3) labels onto the 3D canister."""
    import math
    from PIL import ImageDraw, ImageFont

    def _fb(sz):
        for p in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Helvetica.ttc"):
            if Path(p).exists():
                return ImageFont.truetype(p, sz)
        return ImageFont.load_default()

    if slot == 1:
        im = Image.new("RGB", (300, 288), (18, 116, 62))
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, 300, 56), fill=(12, 74, 42))
        d.rectangle((0, 56, 300, 64), fill=(235, 232, 224))
        d.rectangle((0, 64, 300, 70), fill=(196, 72, 42))
        d.rectangle((0, 224, 300, 232), fill=(235, 232, 224))
        d.rectangle((0, 232, 300, 288), fill=(12, 74, 42))
        specs = (
            ("FUJIFILM", _fb(20), 18, (230, 236, 228)),
            ("CLASSIC", _fb(42), 84, (245, 245, 240)),
            ("NEG", _fb(76), 134, (248, 246, 238)),
            ("SUPERIA NC  135-36", _fb(19), 248, (224, 232, 224)),
        )
    else:
        im = Image.new("RGB", (300, 288), (34, 36, 40))
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, 300, 54), fill=(24, 26, 30))
        d.rectangle((0, 54, 300, 62), fill=(214, 178, 92))
        d.rectangle((0, 62, 300, 67), fill=(198, 42, 42))
        d.rectangle((0, 226, 300, 232), fill=(214, 178, 92))
        d.rectangle((0, 232, 300, 288), fill=(24, 26, 30))
        specs = (
            ("R I C O H", _fb(22), 16, (218, 218, 222)),
            ("GR", _fb(92), 78, (248, 248, 250)),
            ("POSITIVE", _fb(24), 182, (224, 188, 102)),
            ("STREET FILM  135-36", _fb(19), 248, (186, 188, 194)),
        )
    for txt, fnt, y, col in specs:
        tw = d.textlength(txt, font=fnt)
        d.text((int((300 - tw) / 2), y), txt, fill=col, font=fnt)
    label_rgb = np.array(im)

    out = base_rgba.copy()
    lh, lw = label_rgb.shape[:2]
    cx, rx = 69.0, 50.0
    for sx in range(19, 120):
        nx = (sx - cx) / rx
        if abs(nx) >= 0.996:
            continue
        theta = math.asin(nx)
        ui = int(round((theta / (math.pi / 2) * 0.5 + 0.5) * (lw - 1)))
        curve = 7.5 * math.cos(theta)
        y_top = int(round(27.0 + curve))
        y_bot = int(round(177.0 + curve))
        diff = max(0.0, math.cos(theta + 0.35))
        light = 0.34 + 0.68 * (diff ** 0.85)
        spec = 0.28 * math.exp(-((nx + 0.36) / 0.14) ** 2)
        for sy in range(y_top, y_bot + 1):
            if 0 <= sy < out.shape[0] and out[sy, sx, 3] >= 128:
                vi = int(round((sy - y_top) / max(1, (y_bot - y_top)) * (lh - 1)))
                c = label_rgb[vi, ui].astype(np.float32)
                out[sy, sx, :3] = np.clip(c * light + spec * 255.0, 0, 255).astype(np.uint8)
    out[194:, :, 3] = 0
    return out


def _build_shelf_file(art, page):
    """Build J5FILM/S/{page}.BIN: 256-color palette + 4 full 1x1 row-trimmed canisters + 4 crisp 2bpp text blocks."""
    can_rgbas = []
    text_sprites = bytearray()
    for slot in range(4):
        pose = page * 25 + slot * 8
        rgba = np.zeros((480, 720, 4), dtype=np.uint8)
        for (r, g, b, _), (x, y, w, h) in rectangles_for(art, pose, set()):
            rgba[y : y + h, x : x + w] = (r, g, b, 255)
        can = rgba[68:286, 290:480]
        if page == 0 and slot in (1, 3):
            can = _reskin_page1_canister(can, slot)
        fg = can[:, :, 3] >= 128
        ys, xs = np.nonzero(fg)
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        can_rgbas.append((290 + x0, 68 + y1, can[y0:y1, x0:x1]))

        # Brand, Name, Description split into 3 tight 2bpp sprites (mask = 60 + slot)
        custom_text = {
            (0, 1): ("F U J I F I L M", "Classic Neg", "Vintage contrast, pine shadows, copper reds"),
            (0, 3): ("R I C O H", "GR Positive", "Moody street snap, deep charcoal, rich film"),
        }.get((page, slot))
        if custom_text is not None:
            from PIL import ImageDraw, ImageFont
            def _tf(sz, bold=False):
                cands = (
                    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Helvetica.ttc")
                    if bold else ("/System/Library/Fonts/Helvetica.ttc", "/System/Library/Fonts/SFNS.ttf")
                )
                for p in cands:
                    if Path(p).exists():
                        return ImageFont.truetype(p, sz)
                return ImageFont.load_default()
            brand, name, desc = custom_text
            for ty0, ty1, txt, fnt, col, yoff in (
                (304, 326, brand, _tf(13, True), (246, 171, 17, 255), 3),
                (326, 372, name,  _tf(34, True), (242, 242, 242, 255), 4),
                (372, 398, desc,  _tf(15, False), (178, 178, 182, 255), 4),
            ):
                im = Image.new("RGBA", (720, ty1 - ty0), (0, 0, 0, 0))
                dr = ImageDraw.Draw(im)
                tw = dr.textlength(txt, font=fnt)
                dr.text((int(round((720 - tw) / 2)), yoff), txt, fill=col, font=fnt)
                text_sprites.extend(_pack_2bpp_sprite(60 + slot, 0, ty0, np.array(im)))
        else:
            for ty0, ty1 in ((304, 326), (326, 372), (372, 398)):
                text_sprites.extend(_pack_2bpp_sprite(60 + slot, 0, ty0, rgba[ty0:ty1]))
    text_sprites.extend(struct.pack("<H", 0))  # terminator
    text_sprites.extend(bytes(-len(text_sprites) % 4))

    # Shared 255-color ARGB8888 palette x3 brightness levels (100%, 75%, 50%) = 3,072 B
    all_fg = np.concatenate([c[c[:, :, 3] >= 128, :3] for _, _, c in can_rgbas], axis=0)
    q = Image.fromarray(all_fg.reshape(1, -1, 3)).quantize(colors=255, dither=Image.Dither.NONE)
    pal_rgb = np.array(q.getpalette(), dtype=np.uint8).reshape(-1, 3)[:255]
    pal_im = Image.new("P", (1, 1))
    pal_im.putpalette(np.resize(pal_rgb, (256, 3)).tobytes())
    pal_bytes = bytearray()
    for factor in (1.0, 0.75, 0.5):
        pal_bytes.extend(struct.pack("<I", 0))
        for r, g, b in pal_rgb:
            rr = int(round(int(r) * factor))
            gg = int(round(int(g) * factor))
            bb = int(round(int(b) * factor))
            pal_bytes.extend(struct.pack("<I", 0xFF000000 | (rr << 16) | (gg << 8) | bb))
    assert len(pal_bytes) == 3072

    can_records = []
    for orig_x0, y_bot, sub in can_rgbas:
        h, w = sub.shape[:2]
        idx = (
            np.array(
                Image.fromarray(sub[:, :, :3]).quantize(palette=pal_im, dither=Image.Dither.NONE),
                dtype=np.uint8,
            )
            + 1
        )
        idx[sub[:, :, 3] < 128] = 0
        row_offs = []
        spans = bytearray()
        base_off = 8 + h * 2
        for sy in range(h):
            row = idx[sy]
            nz = np.flatnonzero(row)
            row_offs.append(base_off + len(spans))
            if len(nz):
                sx0, sx1 = int(nz[0]), int(nz[-1]) + 1
                spans.append(sx0)
                spans.append(sx1 - sx0)
                spans.extend(row[sx0:sx1].tobytes())
            else:
                spans.extend(b"\x00\x00")
        rec = bytearray(struct.pack("<HHhh", w, h, 360 - orig_x0, y_bot))
        for ro in row_offs:
            assert ro <= 0xFFFF, ro
            rec.extend(struct.pack("<H", ro))
        rec.extend(spans)
        rec.extend(bytes(-len(rec) % 4))
        can_records.append(bytes(rec))

    # Assemble shelf file: 32B header + 3072B pre-dimmed palettes + 4 canisters + text_sprites
    cur = 32 + 3072
    can_offs = []
    for rec in can_records:
        can_offs.append(cur)
        cur += len(rec)
    text_off = cur
    hdr = struct.pack("<4II3I", *can_offs, text_off, 0, 0, 0)
    assert len(hdr) == 32
    blob = hdr + bytes(pal_bytes) + b"".join(can_records) + bytes(text_sprites)
    assert len(blob) <= 0x1D3F0, (page, len(blob))
    return blob


def build_fb_assets(art):
    """Build v21 J5FB base SHELF.BIN (<= 28 KB) + 3 RAM-resident shelf files (S/0.BIN..S/2.BIN)."""
    shelf_files = {}
    shelf_lens = []
    for page in range(3):
        sb = _build_shelf_file(art, page)
        shelf_files[f"J5FILM/S/{page}.BIN"] = sb
        shelf_lens.append(len(sb))

    # 1. Backdrop 480-row ARGB8888 vertical gradient (1,920 B)
    bg = np.zeros((480, 720, 3), dtype=np.uint8)
    for (r, g, b, _), (x, y, w, h) in rectangles_for(art, 76, set()):
        bg[y : y + h, x : x + w] = (r, g, b)
    bg_grad = b"".join(
        struct.pack("<I", 0xFF000000 | (int(r) << 16) | (int(g) << 8) | int(b))
        for r, g, b in bg[:, 360, :]
    )
    assert len(bg_grad) == 1920

    # 2. HUD 2bpp sprites (NO top-left M·FILM | FILM logo!)
    hud = bytearray()
    # a) 3 shelf tabs (y=36..68, masks 50..52)
    for page in range(3):
        rgba = np.zeros((480, 720, 4), dtype=np.uint8)
        for (r, g, b, _), (x, y, w, h) in rectangles_for(art, page * 25, set()):
            if 36 <= y < 68:
                rgba[y : y + h, x : x + w] = (r, g, b, 255)
        hud.extend(_pack_2bpp_sprite(50 + page, 0, 36, rgba[36:68]))

    # b) 4 page dots (y=286..304, masks 60..63)
    for slot in range(4):
        rgba = np.zeros((480, 720, 4), dtype=np.uint8)
        for (r, g, b, _), (x, y, w, h) in rectangles_for(art, slot * 8, set()):
            if 286 <= y < 304:
                rgba[y : y + h, x : x + w] = (r, g, b, 255)
        hud.extend(_pack_2bpp_sprite(60 + slot, 0, 286, rgba[286:304]))

    # c) Bottom key hints (y=440..480, mask 18 = Shelf-only chrome)
    rgba = np.zeros((480, 720, 4), dtype=np.uint8)
    for (r, g, b, _), (x, y, w, h) in rectangles_for(art, 0, set()):
        if y >= 440:
            rgba[y : y + h, x : x + w] = (r, g, b, 255)
    hud.extend(_pack_2bpp_sprite(18, 0, 440, rgba[440:480]))

    # d) Dynamic overlay (chunk 75: IN CAMERA + 12 names, GRAIN/DATE/ROLL pills & live values)
    offsets = struct.unpack_from("<78I", art, 2888)
    off, end = offsets[75], offsets[76]
    by_mask = {}
    while off < end:
        n, mask, r, g, b = struct.unpack_from("<HBBBB", art, off)
        off += 6
        lst = by_mask.setdefault(mask, [])
        for x, y, w, h in struct.iter_unpack("<HHBB", art[off : off + n * 6]):
            lst.append(((r, g, b), (x, y, w, h)))
        off += n * 6
    for mask, items in sorted(by_mask.items()):
        if mask == 255:
            for px0, px1 in ((110, 272), (280, 442), (450, 612)):
                rgba = np.zeros((480, 720, 4), dtype=np.uint8)
                for (r, g, b), (x, y, w, h) in items:
                    if px0 <= x < px1:
                        rgba[y : y + h, x : x + w] = (r, g, b, 255)
                hud.extend(_pack_2bpp_sprite(18, px0, 400, rgba[400:440, px0:px1]))
        elif mask in (1, 3):
            from PIL import ImageDraw, ImageFont
            f_ic = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 14) if Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf").exists() else ImageFont.load_default()
            nm = "Classic Neg" if mask == 1 else "GR Positive"
            ic = Image.new("RGBA", (110, 22), (0, 0, 0, 0))
            ImageDraw.Draw(ic).text((2, 3), nm, fill=(242, 242, 242, 255), font=f_ic)
            hud.extend(_pack_2bpp_sprite(mask, 616, 7, np.array(ic)))
        else:
            rgba = np.zeros((480, 720, 4), dtype=np.uint8)
            for (r, g, b), (x, y, w, h) in items:
                rgba[y : y + h, x : x + w] = (r, g, b, 255)
            hud.extend(_pack_2bpp_sprite(mask, 0, 0, rgba))
    # e) ROLL FULL amber badge (mask 15) right above the ROLL pill when shots >= roll limit
    from PIL import ImageDraw, ImageFont

    def _sys_font(size):
        for p in (
            "/System/Library/Fonts/Helvetica.ttc",
            "/System/Library/Fonts/SFNS.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        ):
            if Path(p).exists():
                return ImageFont.truetype(p, size)
        return ImageFont.load_default()

    f_sm = _sys_font(13)
    f_lbl = _sys_font(14)
    f_md = _sys_font(16)

    badge = Image.new("RGBA", (116, 14), (0, 0, 0, 0))
    bd = ImageDraw.Draw(badge)
    bd.rounded_rectangle((2, 0, 113, 13), radius=6, fill=(246, 171, 17, 255))
    bd.text((14, 0), "ROLL FULL", fill=(16, 16, 16, 255), font=f_sm)
    hud.extend(_pack_2bpp_sprite(15, 472, 387, np.array(badge)))

    # f0) Top-left-of-center Master FILM ON / OFF pill: shared frame+"FILM" on mask 18, ON/OFF on masks 57/58
    f_frame = Image.new("RGBA", (104, 22), (0, 0, 0, 0))
    ff = ImageDraw.Draw(f_frame)
    ff.rounded_rectangle((0, 0, 103, 21), radius=10, outline=(246, 171, 17, 255), width=1)
    ff.text((12, 3), "FILM", fill=(246, 171, 17, 255), font=f_lbl)
    hud.extend(_pack_2bpp_sprite(18, 188, 7, np.array(f_frame)))
    for f_i, (f_txt, f_col) in enumerate((("ON", (246, 171, 17, 255)), ("OFF", (140, 138, 134, 255)))):
        f_val = Image.new("RGBA", (36, 16), (0, 0, 0, 0))
        ImageDraw.Draw(f_val).text((2, 0), f_txt, fill=f_col, font=f_lbl)
        hud.extend(_pack_2bpp_sprite(57 + f_i, 242, 10, np.array(f_val)))

    # f) Top-center LAB pill button (mask 16, x=320..396 y=7..28 — outside Nikon's x=0..134 left rail!)
    lab_btn = Image.new("RGBA", (76, 22), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lab_btn)
    ld.rounded_rectangle((0, 0, 75, 21), radius=10, outline=(246, 171, 17, 255), width=1)
    ld.text((23, 3), "LAB", fill=(246, 171, 17, 255), font=f_lbl)
    hud.extend(_pack_2bpp_sprite(16, 322, 7, np.array(lab_btn)))

    # f2) Top-right LUT strength pill: shared border+"LUT" on mask 18, value text on masks 53..56!
    lut_frame = Image.new("RGBA", (100, 22), (0, 0, 0, 0))
    lf = ImageDraw.Draw(lut_frame)
    lf.rounded_rectangle((0, 0, 99, 21), radius=10, outline=(246, 171, 17, 255), width=1)
    lf.text((12, 3), "LUT", fill=(246, 171, 17, 255), font=f_lbl)
    hud.extend(_pack_2bpp_sprite(18, 420, 7, np.array(lut_frame)))
    for lut_i, lut_txt in enumerate(("1.5x", "2.0x", "0.5x", "1.0x")):
        lut_val = Image.new("RGBA", (40, 16), (0, 0, 0, 0))
        ImageDraw.Draw(lut_val).text((2, 0), lut_txt, fill=(246, 171, 17, 255), font=f_lbl)
        hud.extend(_pack_2bpp_sprite(53 + lut_i, 466, 10, np.array(lut_val)))

    # f3) Top-left dedicated REW (Rewind) pill button on mask 18 (x=100..164, y=7..28)
    rew_btn = Image.new("RGBA", (64, 22), (0, 0, 0, 0))
    rw = ImageDraw.Draw(rew_btn)
    rw.rounded_rectangle((0, 0, 63, 21), radius=10, outline=(246, 171, 17, 255), width=1)
    rw.text((15, 3), "REW", fill=(246, 171, 17, 255), font=f_lbl)
    hud.extend(_pack_2bpp_sprite(18, 100, 7, np.array(rew_btn)))

    # g) Darkroom Lab chrome (mask 17, visible ONLY in Lab mode)
    back_btn = Image.new("RGBA", (88, 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(back_btn)
    d.rounded_rectangle((0, 0, 87, 23), radius=11, outline=(246, 171, 17, 255), width=1)
    d.text((15, 4), "< BACK", fill=(246, 171, 17, 255), font=f_lbl)
    hud.extend(_pack_2bpp_sprite(17, 152, 8, np.array(back_btn)))

    title_im = Image.new("RGBA", (160, 22), (0, 0, 0, 0))
    ImageDraw.Draw(title_im).text((16, 2), "DARKROOM LAB", fill=(246, 171, 17, 255), font=f_md)
    hud.extend(_pack_2bpp_sprite(17, 280, 44, np.array(title_im)))

    for row_i, label_txt in enumerate(("CONTRAST", "SATURATION", "WARMTH  A-B", "TINT  G-M")):
        ry = 102 + row_i * 64
        lbl = Image.new("RGBA", (130, 22), (0, 0, 0, 0))
        ImageDraw.Draw(lbl).text((0, 3), label_txt, fill=(237, 235, 231, 255), font=f_lbl)
        hud.extend(_pack_2bpp_sprite(17, 100, ry, np.array(lbl)))
        for bx, sym in ((270, "-"), (558, "+")):
            btn = Image.new("RGBA", (32, 24), (0, 0, 0, 0))
            bd2 = ImageDraw.Draw(btn)
            bd2.rounded_rectangle((0, 0, 31, 23), radius=11, outline=(110, 108, 104, 255), width=1)
            bd2.text((12, 2), sym, fill=(237, 235, 231, 255), font=f_md)
            hud.extend(_pack_2bpp_sprite(17, bx, ry, np.array(btn)))

    rst_btn = Image.new("RGBA", (136, 26), (0, 0, 0, 0))
    rd2 = ImageDraw.Draw(rst_btn)
    rd2.rounded_rectangle((0, 0, 135, 25), radius=12, outline=(110, 108, 104, 255), width=1)
    rd2.text((16, 5), "RESET RECIPE", fill=(237, 235, 231, 255), font=f_lbl)
    hud.extend(_pack_2bpp_sprite(17, 292, 374, np.array(rst_btn)))

    hud.extend(struct.pack("<H", 0))  # terminator
    hud.extend(bytes(-len(hud) % 4))

    lut = _build_perspective_lut()
    hud_off = 0x820
    assert 24 + len(lut) == 0xA0 and 0xA0 + len(bg_grad) == hud_off
    hud_end = hud_off + len(hud)
    assert hud_end <= 0x8000, hud_end
    hdr = struct.pack("<4s3III", b"J5FB", *shelf_lens, hud_end, 0)
    base_art = hdr + lut + bg_grad + bytes(hud)
    assert len(base_art) == hud_end
    return base_art, shelf_files


def _srgb_to_lin(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _rgb_to_yvu(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    u = 128.0 - 0.168736 * r - 0.331264 * g + 0.500000 * b
    v = 128.0 + 0.500000 * r - 0.418688 * g - 0.081312 * b
    return np.stack([y, v, u], axis=-1)


def _yvu_to_rgb(yvu):
    y, v, u = yvu[..., 0], yvu[..., 1] - 128.0, yvu[..., 2] - 128.0
    r = y + 1.402 * v
    g = y - 0.344136 * u - 0.714136 * v
    b = y + 1.772 * u
    return np.clip(np.stack([r, g, b], axis=-1), 0, 255)


def _lin_to_cineon(x):
    cin_black = 10.0 ** ((95.0 - 685.0) * 0.002 / 0.6)
    lin = np.maximum(x, 0.0) * (1.0 - cin_black) + cin_black
    return np.clip((685.0 + 300.0 * np.log10(lin)) / 1023.0, 0.0, 1.0)


def _apply_spektra_tab(lin_rgb, tab_path):
    raw = np.frombuffer(Path(tab_path).read_bytes(), dtype=np.uint8)
    grid = raw.reshape(33, 33, 33, 3).astype(np.float32) / 255.0
    cin = _lin_to_cineon(lin_rgb)
    c = cin * 32.0
    r0 = np.floor(c[..., 0]).astype(np.int32); r1 = np.minimum(r0 + 1, 32); rf = c[..., 0] - r0
    g0 = np.floor(c[..., 1]).astype(np.int32); g1 = np.minimum(g0 + 1, 32); gf = c[..., 1] - g0
    b0 = np.floor(c[..., 2]).astype(np.int32); b1 = np.minimum(b0 + 1, 32); bf = c[..., 2] - b0
    c00 = grid[b0, g0, r0] * (1 - rf[..., None]) + grid[b0, g0, r1] * rf[..., None]
    c01 = grid[b0, g1, r0] * (1 - rf[..., None]) + grid[b0, g1, r1] * rf[..., None]
    c10 = grid[b1, g0, r0] * (1 - rf[..., None]) + grid[b1, g0, r1] * rf[..., None]
    c11 = grid[b1, g1, r0] * (1 - rf[..., None]) + grid[b1, g1, r1] * rf[..., None]
    c0 = c00 * (1 - gf[..., None]) + c01 * gf[..., None]
    c1 = c10 * (1 - gf[..., None]) + c11 * gf[..., None]
    return np.clip((c0 * (1 - bf[..., None]) + c1 * bf[..., None]) * 255.0, 0, 255)


def _apply_cinestill800t(lin_rgb):
    wb = lin_rgb * np.array([0.84, 0.98, 1.18], dtype=np.float32)
    s = np.log2(np.maximum(wb, 1e-5) / 0.18)
    c = np.array([0.18, 0.18, 0.172], dtype=np.float32) * 3.8
    p = np.array([-0.05, 0.0, -0.05], dtype=np.float32)
    lo = np.array([0.02, 0.032, 0.048], dtype=np.float32)
    hi = np.array([0.97, 0.96, 0.95], dtype=np.float32)
    out = lo + (hi - lo) / (1.0 + np.exp(-c * (s - p)))
    return np.clip(out * 255.0, 0, 255)


def _pchip_interp(xk, yk, x):
    """Monotone cubic Hermite interpolation for silky, overshoot-free analog film S-curves."""
    xk = np.asarray(xk, dtype=np.float64)
    yk = np.asarray(yk, dtype=np.float64)
    h = np.diff(xk)
    delta = np.diff(yk) / h
    n = len(xk)
    d = np.zeros(n, dtype=np.float64)
    for i in range(1, n - 1):
        if delta[i - 1] * delta[i] > 0:
            w1 = 2 * h[i] + h[i - 1]
            w2 = h[i] + 2 * h[i - 1]
            d[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])
    d[0] = ((2 * h[0] + h[1]) * delta[0] - h[0] * delta[1]) / (h[0] + h[1])
    if d[0] * delta[0] <= 0:
        d[0] = 0.0
    elif abs(d[0]) > 3 * abs(delta[0]):
        d[0] = 3 * delta[0]
    d[-1] = ((2 * h[-1] + h[-2]) * delta[-1] - h[-1] * delta[-2]) / (h[-1] + h[-2])
    if d[-1] * delta[-1] <= 0:
        d[-1] = 0.0
    elif abs(d[-1]) > 3 * abs(delta[-1]):
        d[-1] = 3 * delta[-1]
    out = np.empty_like(x, dtype=np.float64)
    for idx, xv in enumerate(x):
        i = np.searchsorted(xk, xv) - 1
        i = max(0, min(n - 2, i))
        t = (xv - xk[i]) / h[i]
        h00 = 2 * t**3 - 3 * t**2 + 1
        h10 = t**3 - 2 * t**2 + t
        h01 = -2 * t**3 + 3 * t**2
        h11 = t**3 - t**2
        out[idx] = h00 * yk[i] + h10 * h[i] * d[i] + h01 * yk[i + 1] + h11 * h[i] * d[i + 1]
    return out


def _make_expressive_lut_single(
    y_ctrl, sv_ctrl, su_ctrl, v_pos, v_neg, u_pos, u_neg, knee, strength
):
    """Bake one 1.5 KB (0x600) L1-cache-locked authentic analog film YVYU LUT.
    - Monotone cubic S-curve (organic toe, 3D midtone contrast, creamy highlight shoulder)
    - Black/White-protected split-toning (no colored fog in pure black or bright white)
    - Asymmetric film-dye tanh chroma shoulder (velvety density, zero digital neon clipping)
    - Non-destructive strength scaling (preserves grounded blacks across 0.5x..2.0x)
    """
    ys = np.arange(256, dtype=np.float64)
    yc1 = _pchip_interp(np.linspace(0, 255, len(y_ctrl)), y_ctrl, ys)
    sv1 = _pchip_interp(np.linspace(0, 255, len(sv_ctrl)), sv_ctrl, ys)
    su1 = _pchip_interp(np.linspace(0, 255, len(su_ctrl)), su_ctrl, ys)

    # Smooth non-destructive tier scaling:
    # 0.5x -> 0.55, 1.0x -> 1.00, 1.5x (default) -> 1.25 (sweet-spot film scan), 2.0x -> 1.55
    scale_map = {0.5: (0.55, 0.55, 0.55), 1.0: (1.0, 1.0, 1.0), 1.5: (1.18, 1.28, 1.22), 2.0: (1.35, 1.55, 1.42)}
    sy, ss, sc = scale_map[strength]

    yc_f = ys + (yc1 - ys) * sy
    # Keep black floor grounded (never milky grey fog!) even at 1.5x / 2.0x
    if y_ctrl[0] > 0:
        max_toe = min(13.0, y_ctrl[0] * 1.25)
        if yc_f[0] > max_toe:
            excess = yc_f[0] - max_toe
            yc_f = yc_f - excess * np.exp(-ys / 32.0)
    yc = np.clip(np.round(yc_f), 0, 255).astype(np.uint8)
    sv = np.clip(np.round(sv1 * ss), -127, 127).astype(np.int8)
    su = np.clip(np.round(su1 * ss), -127, 127).astype(np.int8)

    d = ys - 128.0
    gv = np.where(d >= 0, 1.0 + (v_pos - 1.0) * sc, 1.0 + (v_neg - 1.0) * sc)
    gu = np.where(d >= 0, 1.0 + (u_pos - 1.0) * sc, 1.0 + (u_neg - 1.0) * sc)
    cv = np.clip(np.round(128.0 + np.sign(d) * knee * np.tanh(np.abs(d) * gv / knee)), 0, 255).astype(np.uint8)
    cu = np.clip(np.round(128.0 + np.sign(d) * knee * np.tanh(np.abs(d) * gu / knee)), 0, 255).astype(np.uint8)

    # Guarantee 0 <= cv[V] + sv[Y] <= 255 and 0 <= cu[U] + su[Y] <= 255 at bake time
    # so the ARM926EJ-S inner loop can drop all 6 chroma clamp instructions!
    sv_min, sv_max = int(sv.min()), int(sv.max())
    su_min, su_max = int(su.min()), int(su.max())
    cv = np.clip(cv.astype(np.int32), max(0, -sv_min), min(255, 255 - sv_max)).astype(np.uint8)
    cu = np.clip(cu.astype(np.int32), max(0, -su_min), min(255, 255 - su_max)).astype(np.uint8)

    y_split = np.zeros((256, 4), dtype=np.uint8)
    y_split[:, 0] = yc
    y_split[:, 1] = sv.view(np.uint8)
    y_split[:, 2] = su.view(np.uint8)
    blob = y_split.tobytes() + cv.tobytes() + cu.tobytes()
    assert len(blob) == 0x600, len(blob)
    return blob


def _make_expressive_lut(y_ctrl, sv_ctrl, su_ctrl, v_pos, v_neg, u_pos, u_neg, knee=74.0):
    """Bake 4 selectable LUT strength tiers (0=1.5x, 1=2.0x, 2=0.5x, 3=1.0x) = 6,144 B (0x1800)."""
    tiers = [
        _make_expressive_lut_single(y_ctrl, sv_ctrl, su_ctrl, v_pos, v_neg, u_pos, u_neg, knee, s)
        for s in (1.5, 2.0, 0.5, 1.0)
    ]
    blob = b"".join(tiers)
    assert len(blob) == 0x1800, len(blob)
    return blob


def bake_mfilm_luts():
    """Bake 8 distinct, Frontier/Noritsu-calibrated 1.5 KB analog film YVYU LUTs."""
    return {
        # 02 Classic Neg (Fujifilm NC): punchy vintage contrast, deep cool pine-teal shadows,
        # warm copper-amber upper-mids & reds, muted blues, creamy rolled-off highlights
        "J5FILM/LUTS/02.LUT": _make_expressive_lut(
            y_ctrl =[ 6, 26, 68, 130, 198, 232, 244],
            sv_ctrl=[-1, -6, -7,   1,   5,   3,   0],
            su_ctrl=[ 2,  6,  5,  -2,  -5,  -3,   0],
            v_pos=1.08, v_neg=1.18, u_pos=0.86, u_neg=1.04, knee=72.0,
        ),
        # 03 Leica Vivid (Leica M Micro-Contrast): deep dramatic blacks, cool steel shadows,
        # crisp pure whites, punchy crimson & royal blue, restrained greens
        "J5FILM/LUTS/03.LUT": _make_expressive_lut(
            y_ctrl =[ 0, 16, 56, 126, 202, 242, 252],
            sv_ctrl=[ 0,  0,  2,   3,   1,   0,   0],
            su_ctrl=[ 1,  4,  3,  -1,  -1,   0,   0],
            v_pos=1.28, v_neg=0.92, u_pos=1.25, u_neg=1.10, knee=80.0,
        ),
        # 04 GR Positive (Ricoh GR Positive Film): Tokyo street-snap legend — bold moody S-curve
        # with grounded charcoal toe, cool shadows, warm amber mids, rich dense film saturation
        "J5FILM/LUTS/04.LUT": _make_expressive_lut(
            y_ctrl =[ 6, 22, 60, 126, 198, 234, 244],
            sv_ctrl=[-1, -2, -1,   2,   3,   1,   0],
            su_ctrl=[ 2,  5,  4,  -1,  -3,  -1,   0],
            v_pos=1.24, v_neg=1.18, u_pos=1.16, u_neg=1.22, knee=74.0,
        ),
        # 05 CineStill 800T (Tungsten 500T Cinema): bold cinema teal-cyan shadows & lower-mids
        # crossing over into warm glowing amber-red halation highlights (grounded blacks!)
        "J5FILM/LUTS/05.LUT": _make_expressive_lut(
            y_ctrl =[ 5, 24, 66, 126, 194, 232, 244],
            sv_ctrl=[-2, -7, -8,  -3,   3,   7,   3],
            su_ctrl=[ 3, 10, 12,   6,  -3,  -8,  -3],
            v_pos=1.18, v_neg=1.14, u_pos=1.14, u_neg=1.12, knee=80.0,
        ),
        # 06 Velvia 50 (Fujichrome Slide): deepest glossy slide blacks, bold S-curve, iconic
        # jewel-like hyper-saturation with subtle Velvia magenta-rose twilight undertone
        "J5FILM/LUTS/06.LUT": _make_expressive_lut(
            y_ctrl =[ 0, 14, 52, 124, 202, 242, 252],
            sv_ctrl=[ 1,  4,  5,   4,   2,   0,   0],
            su_ctrl=[ 1,  4,  3,   0,  -1,   0,   0],
            v_pos=1.34, v_neg=1.32, u_pos=1.30, u_neg=1.32, knee=82.0,
        ),
        # 09 Portra 400 (Kodak Portra 400): bright airy open midtones, low-contrast dreamy pastel
        # look, creamy warm-peach skin glow, subtle cool-slate toe, silky matte highlights
        "J5FILM/LUTS/09.LUT": _make_expressive_lut(
            y_ctrl =[12, 42, 88, 144, 198, 228, 240],
            sv_ctrl=[ 0, -1,  3,   5,   4,   2,   0],
            su_ctrl=[ 1,  3, -1,  -5,  -4,  -1,   0],
            v_pos=0.96, v_neg=0.84, u_pos=0.82, u_neg=0.98, knee=62.0,
        ),
        # 10 Gold 200 (Kodak Gold 200): crisp grounded contrast, unmistakable sunny golden-yellow
        # Kodak warmth (distinctly yellower & punchier than 04), vintage cyan-leaning sky blues
        "J5FILM/LUTS/10.LUT": _make_expressive_lut(
            y_ctrl =[ 4, 24, 66, 130, 198, 236, 247],
            sv_ctrl=[ 0,  1,  3,   4,   3,   1,   0],
            su_ctrl=[-1, -5, -9, -12,  -9,  -4,  -1],
            v_pos=1.14, v_neg=0.94, u_pos=0.84, u_neg=1.32, knee=78.0,
        ),
        # 12 Ektar 100 (Kodak Ektar 100): crisp high-definition negative, pronounced cool-cyan
        # shadows paired with ultra-vivid signature Kodak crimson reds & clean bright whites
        "J5FILM/LUTS/12.LUT": _make_expressive_lut(
            y_ctrl =[ 3, 22, 62, 128, 200, 240, 250],
            sv_ctrl=[-1, -4, -2,   3,   2,   0,   0],
            su_ctrl=[ 2,  7,  6,   0,  -1,   0,   0],
            v_pos=1.38, v_neg=1.08, u_pos=1.15, u_neg=1.16, knee=82.0,
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", type=Path)
    parser.add_argument("output", type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--mfilm", type=Path, help="M-Film checkout at the documented revision")
    source.add_argument("--artwork", type=Path, help="Already exported J5A1 SHELF.BIN")
    args = parser.parse_args()
    if args.artwork:
        art = args.artwork.read_bytes()
    else:
        with tempfile.TemporaryDirectory() as temp:
            render_sources(args.mfilm.resolve(), Path(temp))
            art = assemble_atlas(Path(temp), args.mfilm.resolve())
    validate_atlas(art)
    base_art, shelf_files = build_fb_assets(art)
    lut_files = bake_mfilm_luts()
    films = make_films_asset()
    template = args.template.read_bytes()
    stock = (ROOT / "J5_0101.decoded.bin").read_bytes()
    candidate, program, _, heap_size, _, _ = patch(template, stock, None, base_art, stage=True)
    print("Checking camera startup, Film touch events and native vgWritePixels framebuffer output", flush=True)
    boot = verify_cold_boot(candidate, films, heap_size, MFILM_ARENA)
    model = StageModel(base_art, films, heap_size, base_asset=base_art, pose_files=shelf_files)
    hero, frames = verify(candidate, program, [], card_model=model)
    print("Checking the 47 capture regressions and update container", flush=True)
    base, _ = inspect((ROOT / "upstream/J5_0101_patched_v11.1.bin").read_bytes())
    captures = verify_capture_package(
        base, entry_points(packaged=True), candidate, heap_size=heap_size, model_absent_sd=True
    )
    firmware = transform(candidate)
    decoded, report = inspect(firmware)
    assert decoded == candidate and captures == 47
    files = {
        "J5_0101.bin": firmware,
        ASSET_PATH.as_posix(): base_art,
        FILMS_PATH.as_posix(): films,
        **shelf_files,
        **lut_files,
    }
    report.update(
        upstream=UPSTREAM,
        renderer="vgWritePixels (VG_sARGB_8888, 720x10 strips, pre-dimmed palettes, full-frame double-buffer safe, 0 OpenVG paths)",
        atlas_bytes=len(base_art),
        shelf_files_count=len(shelf_files),
        shelf_files_total_bytes=sum(len(v) for v in shelf_files.values()),
        lut_files_count=len(lut_files),
        lut_files_total_bytes=sum(len(v) for v in lut_files.values()),
        asset=ASSET_PATH.as_posix(),
        asset_sha256=hashlib.sha256(base_art).hexdigest(),
        films_asset=FILMS_PATH.as_posix(),
        films_sha256=hashlib.sha256(films).hexdigest(),
        menu_heap_bytes=heap_size,
        lazy_art_allocation_bytes=StageModel.STAGE_ALLOC_BYTES,
        native_preview_frames=len(frames),
        cold_boot_cases=boot,
        ui_cases=model.cases,
        native_capture_cases=captures,
        hardware_validated=False,
    )
    out = args.output
    for name, data in files.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        assert path.read_bytes() == data
    archive = out / "J5-MFilm-v31.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    with zipfile.ZipFile(archive) as z:
        assert set(z.namelist()) == set(files) and z.testzip() is None
        assert all(z.read(name) == data for name, data in files.items())
    hero.save(out / "film-panel.png")
    if getattr(model, "lab_frame", None) is not None:
        model.lab_frame.save(out / "lab-panel.png")
    sample = Image.new("RGB", (720, 480 * len(frames)))
    for index, frame in enumerate(frames):
        sample.paste(frame, (0, index * 480))
    palette = sample.quantize(colors=255, dither=Image.Dither.NONE)
    frames = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    frames[0].save(
        out / "shelf-swipe.gif",
        save_all=True,
        append_images=frames[1:],
        loop=0,
        disposal=2,
        duration=[550] + [45] * (len(frames) - 2) + [750],
    )
    (out / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
