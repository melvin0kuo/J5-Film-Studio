#!/usr/bin/env python3
"""Read-only Nikon J5 container verification and reproducible reverse-engineering inventory."""
import argparse, binascii, hashlib, json, re, struct
from pathlib import Path
ROOT = Path(__file__).resolve().parent

def xor_tables():
    source = (ROOT / 'Firmware1.cs').read_text()
    tables = []
    for number in (1, 2, 3):
        match = re.search(r'Xor_Ord%d_5\s*=\s*\{([^}]+)' % number, source)
        if match is None:
            raise ValueError('Missing XOR table')
        table = bytes(int(x, 16) for x in re.findall(r'0x([0-9a-fA-F]+)', match[1]))
        if len(table) != 256:
            raise ValueError('Invalid XOR table length')
        tables.append(table)
    return tables


def transform(data):
    tables = xor_tables()
    out = bytearray(data)
    for i in range(32, len(out)):
        out[i] ^= tables[0][i & 255] ^ tables[1][(i >> 8) & 255] ^ tables[2][(i >> 16) & 255]
    return bytes(out)

def inspect(raw):
    data = transform(raw)
    if len(data) < 0x50:
        raise ValueError('Truncated header')
    count, header = struct.unpack_from('>II', data, 0x20)
    if count != 1 or header != 0x50:
        raise ValueError('Unsupported J5 container layout')
    offset, length = struct.unpack_from('>II', data, 0x40)
    end = offset + length
    if offset != 0x50 or length < 2 or end + 2 > len(data):
        raise ValueError('Invalid section boundaries')
    checks = dict(module_crc=binascii.crc_hqx(data[offset:end], 0) == 0,
                  container_crc=binascii.crc_hqx(data[:end+2], 0) == 0,
                  xor_roundtrip=transform(data) == raw)
    if not all(checks.values()):
        raise ValueError(f'Integrity check failed: {checks}')
    return data, dict(sha256=hashlib.sha256(raw).hexdigest(), size=len(raw),
                     section_name=data[0x30:0x40].rstrip(b'\0').decode('ascii'),
                     section_offset=offset, section_length=length, checks=checks)

def changed_ranges(a, b):
    if len(a) != len(b):
        raise ValueError('Cannot compare unequal-size images')
    ranges = []
    start = None
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y and start is None: start = i
        if x == y and start is not None:
            ranges.append(dict(start=hex(start), end_exclusive=hex(i), length=i-start)); start=None
    if start is not None: ranges.append(dict(start=hex(start), end_exclusive=hex(len(a)), length=len(a)-start))
    return ranges

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT/'analysis.json')
    args = parser.parse_args()
    stock, metadata = inspect((ROOT/'J5_0101.bin').read_bytes())
    if metadata['sha256'] != '5fae892c396d4213ebf5a4982fa98559c6c79e00f5e6e0cbe6251084cb9b1b04':
        raise ValueError('Unknown original firmware hash')
    report = dict(stock=metadata, variants={}, status='research_only_no_film_color_patch')
    for file in sorted((ROOT/'upstream').glob('*.bin')):
        decoded, entry = inspect(file.read_bytes())
        entry['changes'] = changed_ranges(stock, decoded)
        entry['changed_bytes'] = sum(r['length'] for r in entry['changes'])
        entry['picture_control_diagnostic_region_changed'] = stock[0x367552:0x3684f0] != decoded[0x367552:0x3684f0]
        report['variants'][file.name] = entry
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='variants'},indent=2))
    for name, entry in report['variants'].items():
        print(name, entry['changed_bytes'], 'changed bytes;', len(entry['changes']), 'ranges;', entry['checks'])
if __name__ == '__main__': main()
