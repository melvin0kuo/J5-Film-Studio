#!/usr/bin/env python3
"""Execute actual original/patched ARM code, compare all output buffers.
Synthetic memory only: no sensor, JPEG, NEF, SD card or RTOS simulation.
"""
import hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_PROT_READ,UC_PROT_EXEC,UcError
from unicorn.arm_const import *
from analyze import ROOT,transform
P=0x40001000;AUX=0x40002000;PTR=0x40003000;OUT=0x40004000;PAIR=0x40010000
STOP=0x400ff000

def run(image,table,mono,custom,contrast,*,camera_info=None):
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
 code=image[0x50:];u.mem_map(0x80000,(len(code)+4095)&~4095);u.mem_write(0x80000,code)
 u.mem_protect(0x80000,(len(code)+4095)&~4095,UC_PROT_READ|UC_PROT_EXEC)
 u.mem_map(0x80000000,0x2000000);u.mem_map(0x40000000,0x100000)
 p=bytearray(0xa0);p[0]=custom;p[0x20]=mono
 struct.pack_into('<9h',p,2,16384,0,0,0,16384,0,0,0,16384)
 struct.pack_into('<H',p,0x1e,1)
 p[0x21]=3;p[0x22]=3;p[0x23:0x2a]=bytes([128]*7);p[0x23]=contrast
 struct.pack_into('<I',p,0x2c,table)
 if camera_info is not None:
  if len(camera_info)!=len(p):raise ValueError('Invalid camera parameter fixture size')
  p=bytes(camera_info)
 u.mem_write(P,bytes(p));u.mem_write(PTR,struct.pack('<IIII',OUT,OUT+0x1000,OUT+0x2000,OUT+0x3000))
 guards=(P-16,P+len(p),OUT-16,OUT+0xa000)
 for address in guards:u.mem_write(address,b'J5_GUARD_16BYTES')
 for entry,args in ((0xe298,(P,AUX,PTR)),(0xe2ea,(PAIR,PTR+12,0))):
  if entry==0xe2ea:u.mem_write(PAIR,struct.pack('<II',table,OUT+0x1000+0x1ec))
  for r,v in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2),args):u.reg_write(r,v)
  u.reg_write(UC_ARM_REG_SP,0x400f0000);u.reg_write(UC_ARM_REG_LR,STOP|1)
  try: u.emu_start((entry+0x7ffb0)|1,STOP,count=2000000)
  except UcError as error: raise RuntimeError(dict(entry=hex(entry),pc=hex(u.reg_read(UC_ARM_REG_PC)),lr=hex(u.reg_read(UC_ARM_REG_LR)),sp=hex(u.reg_read(UC_ARM_REG_SP)),table=hex(table),mono=mono,custom=custom,contrast=contrast)) from error
  if u.reg_read(UC_ARM_REG_PC)!=STOP:raise AssertionError('Native code did not return')
  if u.reg_read(UC_ARM_REG_SP)!=0x400f0000:raise AssertionError('Native stack imbalance')
 for address in guards:assert bytes(u.mem_read(address,16))==b'J5_GUARD_16BYTES',hex(address)
 assert bytes(u.mem_read(P,len(p)))==bytes(p),'Input configuration was mutated'
 return bytes(u.mem_read(OUT,0xa000))

if __name__=='__main__':
 base=transform((ROOT/'upstream/J5_0101_patched_v11.1.bin').read_bytes())
 candidate=(ROOT/'build/J5_film_warm.decoded.bin').read_bytes()
 rows=[]
 for slot in range(6):
  table=0x15a0df0+slot*0x4564
  for mono in (0,1):
   for custom in (0,1):
    for contrast in (125,128,131):
     before=run(base,table,mono,custom,contrast);after=run(candidate,table,mono,custom,contrast)
     changed=sum(x!=y for x,y in zip(before,after))
     matrix_before=struct.unpack_from('<9h',before,0x1080)
     matrix_after=struct.unpack_from('<9h',after,0x1080)
     expected_matrix=(16257,478,48,139,16192,53,137,462,15457) if slot==0 and mono==0 and custom==0 else matrix_before
     assert matrix_after==expected_matrix,('matrix output',slot,mono,custom,contrast,matrix_after)
     if slot!=0:assert before==after,(slot,mono,custom,contrast)
     if slot==0:assert changed>0,(slot,mono,custom,contrast)
     rows.append(dict(slot=slot,mono=mono,custom_matrix=custom,contrast=contrast,changed_output_bytes=changed))
 result=dict(passed=True,cases=len(rows),native_executions=len(rows)*4,
             unchanged_other_slots=True,rom_write_protected=True,buffer_canaries_intact=True,exact_matrix_verified=True,hardware_validated=False,cases_detail=rows)
 (ROOT/'build/pipeline-verification.json').write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps({k:v for k,v in result.items() if k!='cases_detail'},indent=2))
