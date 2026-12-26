#!/usr/bin/env python3
"""Package a verified C1.01 image and its two editable data sections."""
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent.parent)]
from analyze import inspect, transform, xor_tables
from style_switch_model import RUNTIME_DELTA
from verify_package_layout import roundtrip, verify


def main(resources, output):
    base, entries, decoded, report = roundtrip()
    report['style_captures_passed'] = verify(base, entries, decoded)
    encoded = transform(decoded)
    readback, checked = inspect(encoded)
    if readback != decoded:
        raise ValueError('Update file does not match the validated image')

    manifest = {
        'size': len(decoded),
        'decodedSHA256': hashlib.sha256(decoded).hexdigest(),
        'defaultSHA256': checked['sha256'],
        'controlsOffset': entries[1]['picture_controls'] - RUNTIME_DELTA,
        'curvesOffset': entries[1]['tone_segments'] - RUNTIME_DELTA,
    }
    resources.mkdir(parents=True, exist_ok=True)
    (resources/'Firmware.template').write_bytes(decoded)
    (resources/'Template.json').write_text(json.dumps(manifest, indent=2)+'\n')
    (resources/'XorTables.dat').write_bytes(b''.join(xor_tables()))
    (resources/'Defaults.json').write_bytes((HERE/'Defaults.json').read_bytes())

    output.mkdir(parents=True, exist_ok=True)
    target = output/'J5_0101.bin'
    target.write_bytes(encoded)
    report.update(scope='Experimental J5 v10 adjustable film profiles', sha256=manifest['defaultSHA256'],
                  filename=target.name, readback_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                  update_file_emitted=True, editable_profile_blocks=manifest)
    if report['sha256'] != report['readback_sha256']:
        raise ValueError('Update file failed disk readback')
    (output/'verification.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]))
