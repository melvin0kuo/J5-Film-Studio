"""Exercise setup, touch, wheel and native vgWritePixels output in the packaged J5 GUI."""

import numpy as np
from card_shelf import HEAP, READY, RUNTIME_DELTA, read, write
from PIL import Image
from prototype import WIDGET
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)


class StageModel:
    stage_ui = True
    STAGE_ALLOC_BYTES = 0x2C000  # 176 KB (30 KB base+Lab + 117 KB shelf + 28.8 KB 10-row ARGB strip)

    def __init__(self, asset, films, heap_size, *, base_asset=None, pose_files=None):
        self.asset = asset
        self.base_asset = base_asset if base_asset is not None else asset
        self.pose_files = pose_files or {}
        self.films = films
        self.heap_size = heap_size
        self.frames = []
        self.cases = []
        self.counts = []
        self._canvas = np.zeros((480, 720, 3), dtype=np.uint8)
        self._strips_seen = []

    def present(self, rects):
        assert not rects, "Direct-pixel renderer must not emit OpenVG vector paths!"
        assert self._strips_seen in (list(range(0, 480, 10)), list(range(60, 300, 10))), self._strips_seen
        self.frames.append(Image.fromarray(self._canvas.copy()))
        self._strips_seen.clear()

    def run(self, cpu, call, callback, tail, live_paths, live_paints):
        storage = 0x41000000
        state = b"J5R2\x08\x03\x01\x02\x01" + bytes([8 ^ 3 ^ 1 ^ 2 ^ 1 ^ 0x5A, 0, 0])
        files = {
            b"/sd0/J5FILM/STATE.BIN": state,
            b"/sd0/J5FILM/DATA/FILMS.BIN": self.films,
            **{b"/sd0/" + k.encode(): v for k, v in self.pose_files.items()},
        }
        art = b"/sd0/J5FILM/DATA/SHELF.BIN"
        size = len(self.base_asset)
        cpu.mem_map(storage, (self.STAGE_ALLOC_BYTES + 4096 + 31) & ~4095)
        cpu.mem_write(storage + self.STAGE_ALLOC_BYTES, b"Atlas end canary")
        opened = {}
        allow_alloc = False
        allocs = []
        opens = []

        # Hook vgWritePixels at [0x8092c9bc] -> stub address 0x41050001
        vg_stub = 0x41050000
        cpu.mem_map(vg_stub, 4096)
        write(cpu, 0x8092C9BC, "<I", vg_stub | 1)

        def on_vg_write_pixels(c, _addr, _len, _data):
            data_ptr = c.reg_read(UC_ARM_REG_R0)
            stride = c.reg_read(UC_ARM_REG_R1)
            fmt = c.reg_read(UC_ARM_REG_R2)
            dx = c.reg_read(UC_ARM_REG_R3)
            sp = c.reg_read(UC_ARM_REG_SP)
            dy, width, height = read(c, sp, "<3i")
            assert fmt == 0x41 and stride == 720 * 4 and dx == 0 and width == 720 and height == 10, (
                hex(data_ptr), stride, hex(fmt), dx, dy, width, height
            )
            assert 0 <= dy < 480 and dy % 10 == 0
            raw = bytes(c.mem_read(data_ptr, stride * height))
            arr = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 4)
            # VG_sARGB_8888 little-endian memory bytes: [B, G, R, A]
            self._canvas[dy : dy + height, :, 0] = arr[:, :, 2]
            self._canvas[dy : dy + height, :, 1] = arr[:, :, 1]
            self._canvas[dy : dy + height, :, 2] = arr[:, :, 0]
            self._strips_seen.append(dy)
            c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

        cpu.hook_add(UC_HOOK_CODE, on_vg_write_pixels, begin=vg_stub, end=vg_stub)

        def hook(address, fn):
            def dispatch(c, addr, length, data):
                regs = [
                    c.reg_read(k) for k in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
                ]
                result = fn(*regs)
                c.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
                c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

            cpu.hook_add(UC_HOOK_CODE, dispatch, begin=address, end=address)

        def allocate(n, *_):
            assert n == self.STAGE_ALLOC_BYTES, (hex(n), hex(self.STAGE_ALLOC_BYTES))
            allocs.append(allow_alloc)
            return storage if allow_alloc else 0

        def op(h, p, mode, _):
            name = bytes(cpu.mem_read(p, 36)).split(b"\x00", 1)[0]
            opens.append(name)
            if name not in files and not mode:
                return 0xF0000002
            opened[h] = (name, mode)
            return 0xF0000000

        def rd(h, dst, n, _):
            name, _ = opened[h]
            data = files[name][:n]
            if name == art:
                assert dst == storage and n == size + 1, (
                    hex(dst),
                    n,
                    size,
                    allocs,
                    read(cpu, tail + 8, "<I"),
                )
            if data:
                cpu.mem_write(dst, data)
            return len(data)

        def wr(h, src, n, _):
            name, mode = opened[h]
            assert mode and (name.endswith(b"/STATE.BIN") or name.endswith(b"/FILMS.BIN") or name.endswith(b"/ROLLS.BIN"))
            files[name] = bytes(cpu.mem_read(src, n))
            return n

        def close(h, *_):
            del opened[h]
            return 0xF0000000

        for addr, fn in [
            (0x2808, op),
            (0x289E, rd),
            (0x2870, wr),
            (0x284C, close),
            (0x39B798, lambda *_: 0x17),
        ]:
            hook(addr + RUNTIME_DELTA, fn)
        hook(0x8082EDB8, allocate)
        cpu.ctl_remove_cache(0x8082EDB8, 0x8082EDD0)
        settings = HEAP + 0x3200
        write(cpu, WIDGET + 0x38, "<H", 332)

        def entry():
            call(callback(0x110), WIDGET, max_instructions=size * 8 + 200_000)
            assert not opened

        entry()
        assert read(cpu, tail, "<I") == (0,) and not allocs
        files[art] = self.base_asset
        entry()
        assert read(cpu, tail, "<I") == (0,) and allocs == [False]
        allow_alloc = True
        for data in (self.base_asset[:-1], self.base_asset + b"!", b"BAD!" + self.base_asset[4:]):
            files[art] = data
            entry()
            assert read(cpu, tail, "<I") == (0,)
        files[art] = self.base_asset
        entry()
        assert read(cpu, tail, "<I") == (READY,) and allocs == [False, True]
        assert read(cpu, tail + 4, "<4B") == (0, 8, 1, 2)
        assert bytes(cpu.mem_read(storage + self.STAGE_ALLOC_BYTES, 16)) == b"Atlas end canary"
        art_opens = opens.count(art)
        self.cases.append(
            "missing, allocation failure, short, oversized, damaged and valid 25KB J5FB base; single 176KB RAM-resident shelf cache"
        )

        def collect(expected_count):
            assert len(self.frames) == expected_count, (expected_count, len(self.frames))
            assert not live_paths and not live_paints
            frames = list(self.frames)
            self.frames.clear()
            return frames

        def draw():
            call(callback(0x108), WIDGET, max_instructions=60_000_000)

        touch = 0x4003B000

        def finger(phase, x, y, n=1):
            write(cpu, touch + 4, "<I", phase)
            write(cpu, touch + 0x24, "<2i", x, y)
            write(cpu, touch + 0x44, "<I", n)
            call(callback(0x168), WIDGET, 0, 1, touch, max_instructions=180_000_000)

        def tap(x, y):
            finger(1, x, y)
            finger(2, x, y, 0)

        # First draw loads S/2.BIN (Archive shelf: Portra 400, Gold 200, Acros 100, Ektar 100)
        draw()
        hero = collect(1)[0]
        shelf_opens_after_init = len([p for p in opens if b"/S/" in p])
        assert shelf_opens_after_init == 1, opens

        # Full horizontal finger drag + release -> ZERO SD reads!
        finger(1, 360, 196)
        for x in [335, 310, 289, 265, 240, 216]:
            finger(3, x, 196)
        during = collect(6)
        finger(2, 216, 196, 0)
        after = collect(1)
        assert len([p for p in opens if b"/S/" in p]) == shelf_opens_after_init
        assert files[b"/sd0/J5FILM/STATE.BIN"] == state
        self.cases.append(
            "native 720x480 vgWritePixels Portra → Gold finger drag and settle with 0 SD reads"
        )

        # Tap center (confirm Gold 200), tap right canister (Acros 100), tap left canister (Gold 200) -> 0 SD reads!
        tap(360, 194)
        collect(1)
        assert read(cpu, settings, "<B") == (9,) and read(cpu, settings + 20, "<B") == (0,)
        tap(545, 190)
        collect(3)  # smooth 3-frame ease: +4, +2, 0
        tap(175, 190)
        collect(3)  # smooth 3-frame ease: -4, -2, 0
        assert len([p for p in opens if b"/S/" in p]) == shelf_opens_after_init

        # Switch shelves: CUSTOM (S/0.BIN), CLASSICS (S/1.BIN), two-finger return to ARCHIVE (S/2.BIN)
        tap(234, 51)
        collect(3)  # -6, -3, 0
        tap(360, 51)
        collect(3)  # +6, +3, 0
        finger(1, 340, 195)
        finger(3, 340, 195, 2)
        finger(2, 340, 195, 0)
        collect(3)  # +6, +3, 0
        assert len([p for p in opens if b"/S/" in p]) == shelf_opens_after_init + 3
        self.cases.append(
            "side canisters, center confirmation, direct shelf tabs and two-finger return in smooth 3-frame vgWritePixels transitions"
        )

        # Cancelled drag + Grain/Date/Roll taps -> 0 SD reads!
        s_before = len([p for p in opens if b"/S/" in p])
        finger(1, 360, 180)
        finger(3, 300, 182)
        collect(1)
        finger(4, 300, 182, 0)
        collect(1)
        assert read(cpu, settings, "<B") == (9,)
        for x in (178, 360, 530):
            tap(x, 419)
            collect(1)
        assert len([p for p in opens if b"/S/" in p]) == s_before
        assert (
            read(cpu, settings + 1, "<B") == (0,)
            and read(cpu, settings + 22, "<B") == (0,)
            and read(cpu, settings + 3, "<B") == (2,)
        )
        self.cases.append(
            "cancelled drag restores focus; Grain, Date, Roll taps retain onscreen focus and persist individually"
        )

        # Leave and reopen cached artwork + dial in both directions (0 SD reads!)
        call(callback(0x128), WIDGET)
        entry()
        assert opens.count(art) == art_opens and read(cpu, tail + 5, "<B") == (9,)
        call(callback(0x120), WIDGET, max_instructions=180_000_000)
        collect(3)
        call(callback(0x11C), WIDGET, max_instructions=180_000_000)
        collect(3)
        assert len([p for p in opens if b"/S/" in p]) == s_before

        # Test M-Film Darkroom Lab Recipe Editor (Touch + Physical Dial/OK/Back!) on Gold 200 (style 9 -> recipe index 5)
        tap(360, 18)  # Tap top-center LAB button (outside Nikon's x=0..134 left rail)
        self.lab_frame = collect(1)[0]
        assert read(cpu, tail + 12, "<3B") == (1, 0, 0)
        orig_films = files[b"/sd0/J5FILM/DATA/FILMS.BIN"]
        # 1. Dial Next -> moves lab_cursor to row 1 (SATURATION), does NOT change focused canister!
        call(callback(0x120), WIDGET, max_instructions=60_000_000)
        collect(1)
        assert read(cpu, tail + 12, "<3B") == (1, 1, 0) and read(cpu, settings + 60, "<I") == (9,)
        # 2. OK -> enters dial edit mode (lab_editing = 1), Dial Next -> SATURATION +1 & persists FILMS.BIN!
        call(callback(0x124), WIDGET, max_instructions=60_000_000)
        collect(1)
        assert read(cpu, tail + 12, "<3B") == (1, 1, 1)
        call(callback(0x120), WIDGET, max_instructions=60_000_000)
        collect(1)
        rec_off = 4 + (9 - 4) * 7
        assert files[b"/sd0/J5FILM/DATA/FILMS.BIN"][rec_off + 2] == orig_films[rec_off + 2] + 1
        # 3. Back -> exits edit mode (still in Lab!), then touch '+' on CONTRAST and '-' on WARMTH A-B
        call(callback(0x128), WIDGET, max_instructions=60_000_000)
        collect(1)
        assert read(cpu, tail + 12, "<3B") == (1, 1, 0)
        tap(574, 110)
        collect(1)
        tap(286, 238)
        collect(1)
        edited_films = files[b"/sd0/J5FILM/DATA/FILMS.BIN"]
        assert len(edited_films) == 64 and edited_films[:4] == b"J5F2"
        assert edited_films[rec_off] == orig_films[rec_off] + 1
        assert edited_films[rec_off + 4] == (orig_films[rec_off + 4] - 1) & 0xFF
        # 4. Tap RESET RECIPE (x=360, y=386) and verify factory defaults restored!
        tap(360, 386)
        collect(1)
        assert files[b"/sd0/J5FILM/DATA/FILMS.BIN"] == orig_films
        # 5. Back -> returns to Shelf (lab_mode = 0)!
        call(callback(0x128), WIDGET, max_instructions=60_000_000)
        collect(1)
        assert read(cpu, tail + 12, "<B") == (0,)
        self.cases.append(
            "M-Film Darkroom Lab: touch + physical dial/OK/Back row selection & editing, FILMS.BIN FNV-1a save, reset, return to shelf"
        )

        # Verify ROLL FULL amber badge appears when shots == 12 on a 12-shot roll!
        write(cpu, settings + 3, "<B", 1)   # roll = 1 (12 shots)
        write(cpu, settings + 20, "<B", 12) # shots = 12 (full!)
        draw()
        full_im = np.array(collect(1)[0])
        # Amber badge at x=474..586, y=387..400 should have bright amber pixels (R > 200, G > 140)
        badge_patch = full_im[387:400, 474:586]
        assert int(np.sum((badge_patch[:, :, 0] > 200) & (badge_patch[:, :, 1] > 140))) > 400
        write(cpu, settings + 20, "<B", 2)  # restore

        # Render all 12 stationary films and verify every single one is distinct!
        hashes = set()
        for film in range(12):
            write(cpu, tail + 5, "<B", film)
            write(cpu, tail + 7, "<B", film // 4)
            write(cpu, settings + 60, "<I", film)
            draw()
            im = collect(1)[0]
            hashes.add(im.tobytes())
        assert len(hashes) == 12, len(hashes)
        self.cases.append(
            "all twelve stationary 1x1 canvases rendered via vgWritePixels (0 OpenVG paths), dial navigation, 0 SD reads within shelf"
        )
        assert bytes(cpu.mem_read(HEAP + self.heap_size, 16)) == b"J5 MENU CANARY!!"
        return hero, [hero] + during + after
