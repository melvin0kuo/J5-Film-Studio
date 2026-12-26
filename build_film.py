#!/usr/bin/env python3
"""Build an OFFLINE EXPERIMENT, not an approved camera update."""
import binascii, hashlib, json, struct, subprocess
from pathlib import Path
from analyze import ROOT, inspect, transform, changed_ranges
def require(condition, message):
    if not condition: raise ValueError(message)

from compile_helper import compile_helper
BUILD = ROOT / "build"
helper = compile_helper()
raw=(ROOT/'upstream/J5_0101_patched_v11.1.bin').read_bytes()
# Check the upstream-published checksum, not only its internal CRC.
checks=(ROOT/'upstream/SHA256SUMS.txt').read_text()
expected=[line.split()[0] for line in checks.splitlines() if line.split()[-1].lstrip('*')=='J5_0101_patched_v11.1.bin']
require(len(expected)==1 and hashlib.sha256(raw).hexdigest()==expected[0], 'Upstream checksum mismatch')
base,meta=inspect(raw);stock,stock_meta=inspect((ROOT/'J5_0101.bin').read_bytes());data=bytearray(base)
require(stock_meta['sha256']=='5fae892c396d4213ebf5a4982fa98559c6c79e00f5e6e0cbe6251084cb9b1b04','Unknown original firmware hash')
HOOK=0x51cfc; ENTRY=0x367558
require(base[HOOK:HOOK+4]==bytes.fromhex('28683a00'), 'Unexpected hook instructions')
require(base[0x367552:0x367606]==stock[0x367552:0x367606], 'Diagnostic arena already modified')
# Diagnostic-only entry returns; preserve adjacent strings and all other code.
data[0x367552:0x367554]=bytes.fromhex('7047')
data[ENTRY:ENTRY+len(helper)]=helper
delta=ENTRY-(HOOK+4);require(delta%2==0 and -0x400000<=delta<0x400000, 'Invalid Thumb BL displacement')
struct.pack_into('<HH',data,HOOK,0xf000|((delta>>12)&0x7ff),0xf800|((delta>>1)&0x7ff))
base_table=0x15a0df0-0x7ffb0
curves=[]
for offset in (0x336,0x1336,0x2336,0x3336):
 start=base_table+offset
 require(base[start:start+4096]==stock[start:start+4096], 'Upstream curve collision')
 original=struct.unpack_from('<2048H',base,start)
 require(all(x<=y for x,y in zip(original,original[1:])), 'Original curve is not monotonic')
 # Gentle raised toe and compressed upper end, in native code-value domain.
 top=max(original);require(top>0, 'Empty curve')
 converted=[]
 for value in original:
  x=value/top
  y=0.012+0.978*x-0.025*x*x
  converted.append(round(top*y))
 require(all(0<=x<=65535 for x in converted), 'Curve overflow')
 require(all(x<=y for x,y in zip(converted,converted[1:])), 'New curve is not monotonic')
 struct.pack_into('<2048H',data,start,*converted)
 curves.append(dict(offset=hex(start),original_endpoints=[original[0],original[-1]],new_endpoints=[converted[0],converted[-1]]))
end=meta['section_offset']+meta['section_length']
struct.pack_into('>H',data,end-2,binascii.crc_hqx(data[0x50:end-2],0))
struct.pack_into('>H',data,end,binascii.crc_hqx(data[:end],0))
encoded=transform(data);decoded,verified=inspect(encoded);require(decoded==data, 'Encoded container differs after decode')
# Prove every upstream non-CRC change remains byte-for-byte intact.
for i,(s,b) in enumerate(zip(stock,base)):
 if s!=b and i not in range(end-2,end+2):require(data[i]==b, f'Upstream patch overwritten at {i:#x}')
(BUILD/'J5_film_warm_EXPERIMENTAL_DO_NOT_FLASH.bin').write_bytes(encoded)
(BUILD/'J5_film_warm.decoded.bin').write_bytes(data)
report=dict(status='OFFLINE_EXPERIMENT_NOT_HARDWARE_VALIDATED',base=meta,output=verified,
 helper_package_offset=hex(ENTRY),helper_length=len(helper),hook_package_offset=hex(HOOK),
 curves=curves,changes=changed_ranges(base,data),upstream_non_crc_changes_preserved=True,
 limitations=['No camera boot or JPEG tests','RGB matrix channel interpretation unverified on hardware','Slot 0 only; no new menu label','Picture Control diagnostic dump disabled','NEF and video behavior unverified'])
(BUILD/'manifest.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k!='changes'},indent=2))
