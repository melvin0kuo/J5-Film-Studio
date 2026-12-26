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
        fg = can[:, :, 3] >= 128
        ys, xs = np.nonzero(fg)
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        can_rgbas.append((290 + x0, 68 + y1, can[y0:y1, x0:x1]))

        # Brand, Name, Description split into 3 tight 2bpp sprites (mask = 60 + slot)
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

    badge = Image.new("RGBA", (156, 16), (0, 0, 0, 0))
    bd = ImageDraw.Draw(badge)
    bd.rounded_rectangle((22, 1, 134, 14), radius=6, fill=(246, 171, 17, 255))
    bd.text((34, 1), "ROLL FULL", fill=(16, 16, 16, 255), font=f_sm)
    hud.extend(_pack_2bpp_sprite(15, 452, 386, np.array(badge)))

    # f) Top-center LAB pill button (mask 16, x=320..400 y=6..29 — outside Nikon's x=0..134 left rail!)
    lab_btn = Image.new("RGBA", (80, 24), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lab_btn)
    ld.rounded_rectangle((0, 0, 79, 23), radius=11, outline=(246, 171, 17, 255), width=1)
    ld.text((25, 4), "LAB", fill=(246, 171, 17, 255), font=f_lbl)
    hud.extend(_pack_2bpp_sprite(16, 320, 6, np.array(lab_btn)))

    # f2) Top-right LUT strength pill: shared border+"LUT" on mask 18, tiny value text on masks 19..22!
    lut_frame = Image.new("RGBA", (108, 24), (0, 0, 0, 0))
    lf = ImageDraw.Draw(lut_frame)
    lf.rounded_rectangle((0, 0, 107, 23), radius=11, outline=(246, 171, 17, 255), width=1)
    lf.text((16, 4), "LUT", fill=(246, 171, 17, 255), font=f_lbl)
    hud.extend(_pack_2bpp_sprite(18, 416, 6, np.array(lut_frame)))
    for lut_i, lut_txt in enumerate(("1.5x", "2.0x", "0.5x", "1.0x")):
        lut_val = Image.new("RGBA", (48, 18), (0, 0, 0, 0))
        ImageDraw.Draw(lut_val).text((2, 1), lut_txt, fill=(246, 171, 17, 255), font=f_lbl)
        hud.extend(_pack_2bpp_sprite(53 + lut_i, 466, 9, np.array(lut_val)))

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


def _make_expressive_lut_single(y_ctrl, sv_ctrl, su_ctrl, v_gain, u_gain, strength):
    """Bake one 1.5 KB (0x600) L1-cache-locked analog film YVYU LUT at the given strength."""
    ys = np.arange(256, dtype=np.float32)
    yc1 = np.clip(np.round(np.interp(ys, np.linspace(0, 255, len(y_ctrl)), y_ctrl)), 0, 255).astype(np.uint8)
    sv1 = np.clip(np.round(np.interp(ys, np.linspace(0, 255, len(sv_ctrl)), sv_ctrl)), -127, 127).astype(np.int8)
    su1 = np.clip(np.round(np.interp(ys, np.linspace(0, 255, len(su_ctrl)), su_ctrl)), -127, 127).astype(np.int8)
    cv1 = np.clip(np.round(128.0 + (ys - 128.0) * v_gain), 0, 255).astype(np.uint8)
    cu1 = np.clip(np.round(128.0 + (ys - 128.0) * u_gain), 0, 255).astype(np.uint8)

    if strength < 1.0:
        a = float(strength)
        yc = np.clip(np.round((1.0 - a) * ys + a * yc1), 0, 255).astype(np.uint8)
        sv = np.clip(np.round(a * sv1), -127, 127).astype(np.int8)
        su = np.clip(np.round(a * su1), -127, 127).astype(np.int8)
        vg = 1.0 + (v_gain - 1.0) * a
        ug = 1.0 + (u_gain - 1.0) * a
        cv = np.clip(np.round(128.0 + (ys - 128.0) * vg), 0, 255).astype(np.uint8)
        cu = np.clip(np.round(128.0 + (ys - 128.0) * ug), 0, 255).astype(np.uint8)
    elif strength > 1.0:
        alpha = min(max(strength - 1.0, 0.0), 1.0)
        yc2 = yc1[yc1]
        sv2 = np.clip(
            (cv1[np.clip(128 + sv1.astype(np.int32), 0, 255)].astype(np.int32) - 128) + sv1[yc1].astype(np.int32),
            -127, 127
        ).astype(np.int8)
        su2 = np.clip(
            (cu1[np.clip(128 + su1.astype(np.int32), 0, 255)].astype(np.int32) - 128) + su1[yc1].astype(np.int32),
            -127, 127
        ).astype(np.int8)
        yc = np.clip(np.round((1.0 - alpha) * yc1 + alpha * yc2), 0, 255).astype(np.uint8)
        sv = np.clip(np.round((1.0 - alpha) * sv1 + alpha * sv2), -127, 127).astype(np.int8)
        su = np.clip(np.round((1.0 - alpha) * su1 + alpha * su2), -127, 127).astype(np.int8)
        cap_v = 1.55 if strength <= 1.6 else 1.80
        cap_u = 1.50 if strength <= 1.6 else 1.75
        vg = min(v_gain ** strength, cap_v) if v_gain > 1.0 else (v_gain ** strength)
        ug = min(u_gain ** strength, cap_u) if u_gain > 1.0 else (u_gain ** strength)
        cv = np.clip(np.round(128.0 + (ys - 128.0) * vg), 0, 255).astype(np.uint8)
        cu = np.clip(np.round(128.0 + (ys - 128.0) * ug), 0, 255).astype(np.uint8)
    else:
        yc, sv, su, cv, cu = yc1, sv1, su1, cv1, cu1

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


def _make_expressive_lut(y_ctrl, sv_ctrl, su_ctrl, v_gain, u_gain):
    """Bake 4 selectable LUT strength tiers (0=1.5x, 1=2.0x, 2=0.5x, 3=1.0x) = 6,144 B (0x1800)."""
    tiers = [
        _make_expressive_lut_single(y_ctrl, sv_ctrl, su_ctrl, v_gain, u_gain, s)
        for s in (1.5, 2.0, 0.5, 1.0)
    ]
    blob = b"".join(tiers)
    assert len(blob) == 0x1800, len(blob)
    return blob


def bake_mfilm_luts():
    """Bake 8 expressive 1.5 KB L1-locked analog film YVYU LUTs (02/03/04/05/06/09/10/12.LUT)."""
    return {
        # 02 Fuji Soft: Fujicolor Superia / Classic Chrome cool-emerald greens, cyan shadows, creamy highlights
        "J5FILM/LUTS/02.LUT": _make_expressive_lut(
            y_ctrl =[18, 66, 130, 198, 240],
            sv_ctrl=[-5, -6, -4, -1,  0],
            su_ctrl=[ 5,  4,  2,  0,  0],
            v_gain=0.92, u_gain=0.96,
        ),
        # 03 Leica Vivid: deep Leica M micro-contrast blacks, rich dramatic crimson/blue punch, clean whites
        "J5FILM/LUTS/03.LUT": _make_expressive_lut(
            y_ctrl =[ 0, 36, 122, 206, 248],
            sv_ctrl=[ 0,  3,  4,  1,  0],
            su_ctrl=[ 4,  1, -2,  0,  0],
            v_gain=1.34, u_gain=1.24,
        ),
        # 04 Kodak Warm: Kodak ColorPlus / Ultramax sunny honey-amber warmth & cozy golden midtones
        "J5FILM/LUTS/04.LUT": _make_expressive_lut(
            y_ctrl =[14, 62, 132, 200, 242],
            sv_ctrl=[ 3,  6,  7,  4,  1],
            su_ctrl=[-2, -7, -9, -5, -1],
            v_gain=1.18, u_gain=1.12,
        ),
        # 05 CineStill 800T: cinema tungsten cyan-blue shadows & midtones, warm glowing highlights
        "J5FILM/LUTS/05.LUT": _make_expressive_lut(
            y_ctrl =[ 8, 44, 120, 196, 240],
            sv_ctrl=[-5, -7, -5, -1,  1],
            su_ctrl=[10, 12,  8,  2, -1],
            v_gain=1.16, u_gain=1.12,
        ),
        # 06 Velvia 50: crushed slide blacks, lush high-saturation emerald/crimson, clean white highlights
        "J5FILM/LUTS/06.LUT": _make_expressive_lut(
            y_ctrl =[ 0, 38, 122, 206, 246],
            sv_ctrl=[ 2,  5,  4,  1,  0],
            su_ctrl=[ 6,  3, -1,  0,  0],
            v_gain=1.40, u_gain=1.36,
        ),
        # 09 Portra 400: airy lifted pastel shadows, creamy warm peach-golden midtones, gentle highlights
        "J5FILM/LUTS/09.LUT": _make_expressive_lut(
            y_ctrl =[22, 68, 130, 194, 238],
            sv_ctrl=[-2,  2,  4,  2,  0],
            su_ctrl=[ 5,  1, -4, -2,  0],
            v_gain=0.98, u_gain=0.94,
        ),
        # 10 Gold 200: unmistakable sunny nostalgic Kodak golden-amber warmth, zero green cast
        "J5FILM/LUTS/10.LUT": _make_expressive_lut(
            y_ctrl =[10, 56, 128, 198, 242],
            sv_ctrl=[ 2,  5,  6,  4,  1],
            su_ctrl=[-3, -8, -10, -6, -2],
            v_gain=1.18, u_gain=1.14,
        ),
        # 12 Ektar 100: crisp high-contrast negative, deep cool-cyan shadows, ultra-vivid reds & clean whites
        "J5FILM/LUTS/12.LUT": _make_expressive_lut(
            y_ctrl =[ 6, 48, 124, 204, 245],
            sv_ctrl=[-2,  1,  3,  1,  0],
            su_ctrl=[ 7,  3,  0,  0,  0],
            v_gain=1.42, u_gain=1.28,
        ),
    }


def _make_hwpc_table(base_tbl, black_lift=0.0, white_cap=1.0, contrast=1.0, mid_bias=0.0, sat_scale=1.0, hue_deg=0.0):
    """Build a 17,764-byte (0x4564) EXPEED 5A hardware Picture Control table from a stock base table."""
    buf = bytearray(base_tbl)
    assert len(buf) == 0x4564

    # 1. Shape all 4 hardware 13-bit tone curves (+0x0336, +0x1336, +0x2336, +0x3336)
    for c_off in (0x0336, 0x1336, 0x2336, 0x3336):
        c = np.frombuffer(buf[c_off : c_off + 0x1000], dtype="<u2").astype(np.float32)
        t = np.clip(c / 8190.0, 0.0, 1.0)
        # Smooth S-curve around 0.5 + midtone shift + matte black lift + creamy highlight roll-off
        s = np.clip(0.5 + (t - 0.5) * contrast + mid_bias * 4.0 * t * (1.0 - t), 0.0, 1.0)
        # Apply gentle S-knee using smoothstep blend when contrast > 1
        out_t = black_lift + s * (white_cap - black_lift)
        out_u16 = np.clip(np.round(out_t * 8190.0), 0, 8190).astype("<u2")
        out_u16 = np.maximum.accumulate(out_u16)
        buf[c_off : c_off + 0x1000] = out_u16.tobytes()

    # 2. Tune the 7-row chroma matrix at +0x43e0 (keep Y=[1224,2403,469] intact, scale & rotate 2x2 chroma)
    # Row layout (7 x s16 = 14B): [Y_r, Y_g, Y_b, c00, c01, c10, c11]
    rad = np.deg2rad(hue_deg)
    cs, sn = float(np.cos(rad)), float(np.sin(rad))
    m = np.frombuffer(buf[0x43e0 : 0x43e0 + 7 * 14], dtype="<i2").reshape(7, 7).copy()
    for r in range(7):
        a, b, c0, d = [float(x) * sat_scale for x in m[r, 3:7]]
        # 2D rotation on chroma plane
        m[r, 3] = int(np.clip(round(a * cs - b * sn), -600, 600))
        m[r, 4] = int(np.clip(round(a * sn + b * cs), -600, 600))
        m[r, 5] = int(np.clip(round(c0 * cs - d * sn), -600, 600))
        m[r, 6] = int(np.clip(round(c0 * sn + d * cs), -600, 600))
    buf[0x43e0 : 0x43e0 + 7 * 14] = m.astype("<i2").tobytes()
    return bytes(buf)


def bake_hwpc_tables(template):
    """Bake 8 custom EXPEED 5A hardware 3D Picture Control tables (60 FPS LiveView + 0ms capture)."""
    BASE = 0x0007ffb0
    SZ = 0x4564
    std  = template[0x015a0df0 - BASE : 0x015a0df0 - BASE + SZ]
    viv  = template[0x015a98b8 - BASE : 0x015a98b8 - BASE + SZ]
    port = template[0x015b2380 - BASE : 0x015b2380 - BASE + SZ]
    land = template[0x015b68e4 - BASE : 0x015b68e4 - BASE + SZ]
    return {
        # 02 Fuji Soft: airy lifted matte blacks, creamy highlights, cool emerald pastel
        "J5FILM/HWPC/02.BIN": _make_hwpc_table(port, black_lift=0.065, white_cap=0.955, contrast=0.96, mid_bias=0.02,  sat_scale=0.95, hue_deg=-6.0),
        # 03 Leica Vivid: deep Leica M crushed blacks, dramatic micro-contrast & rich crimson/blue
        "J5FILM/HWPC/03.BIN": _make_hwpc_table(viv,  black_lift=0.000, white_cap=0.990, contrast=1.18, mid_bias=-0.02, sat_scale=1.18, hue_deg=2.0),
        # 04 Kodak Warm: cozy lifted shadows, sunny honey-amber warmth
        "J5FILM/HWPC/04.BIN": _make_hwpc_table(std,  black_lift=0.045, white_cap=0.965, contrast=1.02, mid_bias=0.03,  sat_scale=1.14, hue_deg=9.0),
        # 05 CineStill 800T: moody cinema shadows, rolled highlights, tungsten cyan-blue shift
        "J5FILM/HWPC/05.BIN": _make_hwpc_table(std,  black_lift=0.030, white_cap=0.950, contrast=1.12, mid_bias=-0.03, sat_scale=1.16, hue_deg=-13.0),
        # 06 Velvia 50: crushed slide film blacks, steep contrast, ultra-lush saturation
        "J5FILM/HWPC/06.BIN": _make_hwpc_table(viv,  black_lift=0.000, white_cap=0.985, contrast=1.22, mid_bias=-0.01, sat_scale=1.28, hue_deg=-2.0),
        # 09 Portra 400: lifted pastel matte blacks, soft creamy highlights, warm peach skin tones
        "J5FILM/HWPC/09.BIN": _make_hwpc_table(port, black_lift=0.080, white_cap=0.945, contrast=0.92, mid_bias=0.02,  sat_scale=0.96, hue_deg=6.0),
        # 10 Gold 200: classic sunny Kodak golden-amber warmth & nostalgic punch
        "J5FILM/HWPC/10.BIN": _make_hwpc_table(std,  black_lift=0.038, white_cap=0.965, contrast=1.06, mid_bias=0.02,  sat_scale=1.18, hue_deg=11.0),
        # 12 Ektar 100: crisp high-contrast negative, vivid reds & deep cool shadows
        "J5FILM/HWPC/12.BIN": _make_hwpc_table(land, black_lift=0.015, white_cap=0.980, contrast=1.16, mid_bias=-0.01, sat_scale=1.24, hue_deg=3.0),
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
    films = make_films_asset()
    template = args.template.read_bytes()
    lut_files = bake_hwpc_tables(template)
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
