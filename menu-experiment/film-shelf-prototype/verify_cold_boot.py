"""Run the J5's native resource startup and first shooting paths without a Menu event."""
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R5, UC_ARM_REG_R7,
    UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP,
)

from prototype import RUNTIME_DELTA, open_camera
from verify_menu_layout import HEAP, ROOT_SLOT, ROM_MENU, SUCCESS, read, write

STATE = b'J5R2\x0a\x03\x01\x00\x01\x53\x00\x00'
STATE_FILE = b'/sd0/J5FILM/STATE.BIN'
FILMS_FILE = b'/sd0/J5FILM/DATA/FILMS.BIN'


def verify_cold_boot(decoded, films, heap_size, state_io_entry):
    camera, call = open_camera(decoded, (b'', {}), packaged=True, decoded_image=decoded)
    settings = HEAP + 0x3200
    camera.mem_write(HEAP, b'\xff' * heap_size)
    camera.mem_write(HEAP + heap_size, b'MFILM end canary')
    files = {STATE_FILE: STATE, FILMS_FILE: films}
    reads, writes, allocations = [], [], []
    mounted = True
    allocator_ok = False
    open_files = {}

    def intercept(address, fn):
        def dispatch(cpu, _, size, context):
            args = [cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)]
            cpu.reg_write(UC_ARM_REG_R0, fn(*args))
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
        camera.hook_add(UC_HOOK_CODE, dispatch, begin=address, end=address)

    def allocate(size, _, __):
        allocations.append(size)
        assert size == heap_size
        return HEAP if allocator_ok else 0

    ROLLS_FILE = b'/sd0/J5FILM/ROLLS.BIN'
    def open_file(handle, name, mode):
        path = bytes(camera.mem_read(name, 32)).split(b'\0', 1)[0]
        assert path in (STATE_FILE, FILMS_FILE, ROLLS_FILE)
        (writes if mode else reads).append(path)
        if not mounted or (mode == 0 and path not in files):
            return SUCCESS + 9
        assert handle not in open_files and mode in (0, 0x301)
        open_files[handle] = path
        return SUCCESS

    def read_file(handle, dest, length):
        data = files[open_files[handle]][:length]
        if data:
            camera.mem_write(dest, data)
        return len(data)

    def write_file(handle, source, length):
        files[open_files[handle]] = bytes(camera.mem_read(source, length))
        return length

    def close_file(handle, _, __):
        del open_files[handle]
        return SUCCESS

    intercept(0x8082edb8, allocate)
    for addr, func in ((0x2808, open_file), (0x289e, read_file), (0x2870, write_file),
                       (0x284c, close_file), (0xda8, lambda *_: SUCCESS)):
        intercept(addr + RUNTIME_DELTA, func)

    # Start at the real owner of ROM_MENU. Its earlier resource initializers run as well.
    call(0xf5b30)
    assert read(camera, ROOT_SLOT, '<I') == (ROM_MENU,) and not reads and not writes
    allocator_ok = True
    call(0xf5b30)
    assert read(camera, ROOT_SLOT, '<I') == (HEAP,), 'resource startup left the menu root on ROM'
    assert reads == writes == [] and allocations == [heap_size, heap_size]
    assert read(camera, settings + 20, '<4B') == (0, 0, 0, 0), 'dirty heap passed as restored settings'

    # The physical camera card has this exact Acros / HIGH / 12 / 00 / Date ON record.
    params, owner = 0x40041000, 0x40041200
    def controls():
        camera.mem_write(params, bytes(0xa0))
        write(camera, params + 44, '<I', 0x015a0df0)
        write(camera, owner, '<I', 0x12345678)
        camera.reg_write(UC_ARM_REG_R7, params)
        camera.reg_write(UC_ARM_REG_R5, owner)
        # Execute the actual patched BL at the tail of native Picture Control setup.
        camera.reg_write(UC_ARM_REG_LR, 0)
        camera.reg_write(UC_ARM_REG_SP, 0x400f0000)
        camera.emu_start((0x51cfc + RUNTIME_DELTA) | 1, 0x51d00 + RUNTIME_DELTA, count=2_000_000)
        assert camera.reg_read(UC_ARM_REG_PC) == 0x51d00 + RUNTIME_DELTA
        assert camera.reg_read(UC_ARM_REG_R0) == 0x12345678
        return read(camera, params + 44, '<I')[0]

    job, desc = 0x40041500, 0x40041600
    write(camera, job + 12, '<I', desc)
    write(camera, desc, '<I', 0x40200000)
    write(camera, desc + 12, '<II', 2000, 1200)
    jpeg = (read(camera, 0x15cf584 + RUNTIME_DELTA, '<I')[0] & ~1) - RUNTIME_DELTA
    mounted = False
    assert controls() == 0x015a0df0
    assert call(jpeg, 0x40041700, 1, job) == SUCCESS
    assert writes == [] and files[STATE_FILE] == STATE, 'unread state must survive first JPEG'

    mounted = True
    for damaged in (STATE[:5], STATE[:9] + b'\x00\x00\x00'):
        files[STATE_FILE] = damaged
        assert call(jpeg, 0x40041700, 1, job) == SUCCESS
        assert files[STATE_FILE] == damaged and not writes
    files[STATE_FILE] = STATE
    assert controls() == 0x015ade1c, 'first SD-ready Picture Control must apply Acros'
    assert read(camera, params + 0x20, '<B') == (1,)
    assert read(camera, settings, '<4B') == (10, 3, 0, 1)
    assert read(camera, settings + 20, '<4B') == (0, 1, 1, 255)
    loaded_reads = reads.copy()
    assert controls() == 0x015ade1c and reads == loaded_reads
    # Keep the card fixture through the actual JPEG effect code. Only RTC,
    # coherency and the external encoder are platform stubs.
    yuv = 0x40200000
    camera.mem_map(yuv, 0x500000)
    camera.mem_write(yuv, bytes([128]) * (2000 * 1200 * 2))
    rtc, rtc_table, rtc_read = 0x40041800, 0x40041840, 0x40041880
    write(camera, rtc, '<I', rtc_table)
    write(camera, rtc_table + 0x18, '<I', rtc_read | 1)
    intercept(0x32d81a + RUNTIME_DELTA, lambda *_: rtc)
    def read_clock(_, target, __):
        camera.mem_write(target, bytes([26, 11, 21, 0, 0, 0, 0, 0]))
        return SUCCESS
    intercept(rtc_read, read_clock)
    cleans = []
    def clean_cache(*_):
        cleans.append(True)
        return 0
    intercept(0x000800e8, clean_cache)
    stop, stack = 0x400f0000, 0x4007f000
    camera.reg_write(UC_ARM_REG_SP, stack)
    camera.reg_write(UC_ARM_REG_LR, stop | 1)
    for reg, arg in ((UC_ARM_REG_R0, 0x40041700), (UC_ARM_REG_R1, 1), (UC_ARM_REG_R2, job)):
        camera.reg_write(reg, arg)
    camera.emu_start((jpeg + RUNTIME_DELTA) | 1, stop, count=60_000_000)
    assert camera.reg_read(UC_ARM_REG_PC) == stop and camera.reg_read(UC_ARM_REG_SP) == stack
    assert camera.reg_read(UC_ARM_REG_R0) == SUCCESS and cleans == [True]
    assert files[STATE_FILE] == b'J5R2\x0a\x03\x01\x01\x01\x52\x00\x00'
    sample = camera.mem_read(yuv, 12000)
    assert max(abs(value - 128) for value in sample[::2]) > 14 and set(sample[1::2]) == {128}
    y0, v, _, u = read(camera, yuv + (1116 * 2000 + 1748) * 2, '<4B')
    assert y0 >= 180 and v >= 175 and u <= 85
    # Re-entering resource setup or receiving later GUI callbacks must not reset an active roll.
    call(0xf5b30)
    assert allocations == [heap_size, heap_size] and controls() == 0x015ade1c
    assert reads == loaded_reads
    # A separate boot whose first file-capable operation is the full-size JPEG.
    # Use Grain/Date OFF to isolate original encoder delegation and the persisted counter.
    write(camera, ROOT_SLOT, '<I', 0)
    camera.mem_write(HEAP, b'\xa5' * heap_size)
    call(0xf5b30)
    def record(shots):
        fields = bytes([10, 0, 1, shots, 0, 10 ^ 1 ^ shots ^ 0x5a, 0, 0])
        return b'J5R2' + fields
    files[STATE_FILE] = record(7)
    camera.mem_write(yuv, bytes([128] * 64))   # Fresh sensor frame for the separate boot
    assert call(jpeg, 0x40041700, 1, job) == SUCCESS
    assert read(camera, settings + 20, '<B') == (8,) and files[STATE_FILE] == record(8)
    assert [w for w in writes if w == STATE_FILE] == [STATE_FILE, STATE_FILE] and controls() == 0x015ade1c
    # A menu change while a state read owns the I/O gate is queued. On release
    # the loaded bytes must not overwrite that new edit or drop the save request.
    write(camera, settings + 44, '<B', 1)
    write(camera, settings + 20, '<B', 9)
    call(state_io_entry + 2, settings)
    assert files[STATE_FILE] == record(8) and read(camera, settings + 45, '<B') == (1,)
    write(camera, settings + 44, '<B', 0)
    call(state_io_entry, settings)
    assert files[STATE_FILE] == record(9) and read(camera, settings + 44, '<2B') == (0, 0)
    # Restore v1, used by cameras upgraded from the older 8-stock panel.
    files[STATE_FILE] = b'J5R1' + bytes([7, 2, 3, 5, 7 ^ 2 ^ 3 ^ 5 ^ 0x5a, 0, 0, 0])
    call(state_io_entry, settings)
    assert read(camera, settings, '<4B') == (7, 2, 0, 3)
    assert read(camera, settings + 20, '<4B') == (5, 1, 0, 255)
    assert read(camera, HEAP + heap_size, '<16s') == (b'MFILM end canary',)
    assert not open_files

    return ['native resource startup from NULL, dirty allocation, no MENU or LiveView callback',
            'first unavailable/short/corrupt SD reads preserve state through full-size JPEG',
            'first ready Picture Control applies restored Acros and subsequent frames reuse it',
            'actual card fixture through first full-size YVYU buffer: high grain, amber date, 00 to 01',
            'allocation failure retains ROM; repeated successful resource initialization preserves settings',
            'JPEG-first cold boot restores the previous roll and persists 07 to 08 exactly once',
            'a pending save survives a competing state read; J5R1 remains readable']
