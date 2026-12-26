#!/usr/bin/env python3
"""Bounded Thumb CFG listing; addresses are decoded package offsets, not runtime."""
from pathlib import Path
import argparse, struct
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
ROOT=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('addresses',nargs='+',type=lambda x:int(x,0));p.add_argument('--image',type=Path,default=ROOT/'J5_0101.decoded.bin');p.add_argument('--limit',type=int,default=600);a=p.parse_args()
b=a.image.read_bytes();cs=Cs(CS_ARCH_ARM,CS_MODE_THUMB)
for entry in a.addresses:
 print('\nENTRY',hex(entry)); pending=[entry]; seen=set(); lines={}
 while pending and len(seen)<a.limit:
  at=pending.pop()
  if at in seen or at<0 or at+4>len(b):continue
  seen.add(at)
  ins=next(cs.disasm(b[at:at+4],at,count=1),None)
  if ins is None:continue
  m,o=ins.mnemonic,ins.op_str;extra=''
  h=struct.unpack_from('<H',b,at)[0]
  if h&0xf800 in (0x4800,0xa000):
   ptr=((at+4)&~3)+(h&255)*4
   if h&0xf800==0x4800:
    val=struct.unpack_from('<I',b,ptr)[0];extra=f' ; literal @{ptr:#x} = {val:#x}'
   else:
    val=b[ptr:ptr+120].split(b'\0')[0];extra=f' ; ADR @{ptr:#x} {val!r}'
  lines[at]=f'{at:08x} {m:8} {o}{extra}'
  if m.startswith('b') and m not in ('bl','blx','bx','bics','bkpt') and o.startswith('#'):
   target=int(o[1:],0)
   if abs(target-entry)<0x10000:pending.append(target)
   if m=='b':continue
  if (m=='pop' and 'pc' in o) or m=='bx' or (m=='mov' and o.startswith('pc')):continue
  pending.append(at+ins.size)
 for at in sorted(lines):print(lines[at])
 if len(seen)>=a.limit:print('TRUNCATED: instruction limit reached')
