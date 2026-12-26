"""Round-trip the camera-layout prototype in memory. Do not emit update files."""
import binascii
import hashlib
import struct

from analyze import ROOT, inspect, transform
from style_switch_model import PACKAGE_CODE_OFFSET, RUNTIME_DELTA, entry_points, patch_image

BASE_SHA = '974a1d37ce577c862021f042c1bd7cd58ebafc53c17c79837f7471bf6653ac95'
STOCK_SHA = '5fae892c396d4213ebf5a4982fa98559c6c79e00f5e6e0cbe6251084cb9b1b04'


def roundtrip():
    raw = (ROOT/'upstream/J5_0101_patched_v11.1.bin').read_bytes()
    original = (ROOT/'J5_0101.bin').read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASE_SHA or hashlib.sha256(original).hexdigest() != STOCK_SHA:
        raise ValueError('Image hashes do not match the audited C1.01 inputs')
    stock = transform(original)
    base, metadata = inspect(raw)
    entries = entry_points(packaged=True)
    patched = bytearray(patch_image(base, entries, menu=True, packaged=True))
    code_length = len(entries[0])
    arena = slice(PACKAGE_CODE_OFFSET, PACKAGE_CODE_OFFSET+code_length)
    if stock[arena] != base[arena]:
        raise ValueError('Diagnostic storage overlaps an XCQi change')
    first_address = PACKAGE_CODE_OFFSET + RUNTIME_DELTA
    if not all(first_address <= address < first_address+code_length for address in entries[1].values()):
        raise ValueError('Some extension entry points fall outside the encoded image')
    start = metadata['section_offset']
    end = start + metadata['section_length']
    if len(patched) != len(base) or patched[:start] != base[:start] or patched[end+2:] != base[end+2:]:
        raise ValueError('Update image layout changed')
    struct.pack_into('>H', patched, end-2, binascii.crc_hqx(patched[start:end-2], 0))
    struct.pack_into('>H', patched, end, binascii.crc_hqx(patched[:end], 0))
    redecoded, report = inspect(transform(patched))
    if redecoded != patched:
        raise ValueError('Re-encoding changed the patched layout')
    report.update(
        scope='In-memory container validation',
        grain_in_native_jpeg=False,
        hardware_validated=False,
        update_file_emitted=False,
        installed_program_bytes=code_length,
    )
    return base, entries, redecoded, report
