#!/usr/bin/env python3
"""Experimental execution of native parameter generator with synthetic inputs.
This does not emulate the sensor, JPEG encoder or camera hardware.
"""
from pathlib import Path
import json, struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_MEM_INVALID, UC_HOOK_CODE, UC_HOOK_MEM_READ, UcError
from unicorn.arm_const import *
ROOT=Path(__file__).resolve().parent
b=(ROOT/'J5_0101.decoded.bin').read_bytes()[0x50:]
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
u.mem_map(0x80000,(len(b)+4095)&~4095);u.mem_write(0x80000,b)
u.mem_map(0x80000000,0x2000000)
u.mem_map(0x40000000,0x100000)
P=0x40001000; AUX=0x40002000; OUT=0x40004000; PTR=0x40003000
params=bytearray(0xa0)
# Neutral synthetic input: no custom matrix, no monochrome; normal centered controls.
params[0x1e:0x20]=struct.pack('<H',1)
params[0x21]=3;params[0x22]=3
params[0x23:0x2a]=bytes([0x80]*7)
# Native slot 0 table, registered by stock code at package 0x23988e.
struct.pack_into('<I',params,0x2c,0x15a0df0)
u.mem_write(P,bytes(params));u.mem_write(PTR,struct.pack('<IIII',OUT,OUT+0x1000,OUT+0x2000,OUT+0x3000))
u.reg_write(UC_ARM_REG_R0,P);u.reg_write(UC_ARM_REG_R1,AUX);u.reg_write(UC_ARM_REG_R2,PTR)
u.reg_write(UC_ARM_REG_SP,0x400f0000);u.reg_write(UC_ARM_REG_LR,0x400ff001)
trace=[];invalid=[];table_reads=set()
def read_table(uc,access,addr,size,value,user):
 if 0x15a0df0 <= addr < 0x15a0df0+0x4564: table_reads.add(addr-0x15a0df0)
u.hook_add(UC_HOOK_MEM_READ,read_table)
def oncode(uc,addr,size,user):
 trace.append(addr)
 if len(trace)>64:trace.pop(0)
def bad(uc,access,addr,size,value,user):
 invalid.append(dict(access=access,address=hex(addr),size=size,pc=hex(uc.reg_read(UC_ARM_REG_PC))))
 return False
u.hook_add(UC_HOOK_CODE,oncode);u.hook_add(UC_HOOK_MEM_INVALID,bad)
result={'kind':'synthetic_native_parameter_execution','hardware_validated':False}
try:
 u.emu_start((0xe298-0x50+0x80000)|1,0x400ff000,count=2000000)
 result['parameter_stage_returned']=u.reg_read(UC_ARM_REG_PC)==0x400ff000
 u.mem_write(0x4000e000,struct.pack('<II',0x15a0df0,OUT+0x1000+0x1ec))
 u.reg_write(UC_ARM_REG_R0,0x4000e000);u.reg_write(UC_ARM_REG_R1,PTR+12)
 u.reg_write(UC_ARM_REG_SP,0x400f0000);u.reg_write(UC_ARM_REG_LR,0x400ff001)
 u.emu_start((0xe2ea-0x50+0x80000)|1,0x400ff000,count=2000000)
 result['returned']=u.reg_read(UC_ARM_REG_PC)==0x400ff000
except UcError as e:
 result['returned']=False;result['error']=str(e)
result['table_read_offsets']=[hex(x) for x in sorted(table_reads)]
result['output_table_pointers']=[dict(offset=hex(i),table_offset=hex(struct.unpack_from('<I',bytes(u.mem_read(OUT+i,4)))[0]-0x15a0df0)) for i in range(0,0x8000,4) if 0x15a0df0<=struct.unpack_from('<I',bytes(u.mem_read(OUT+i,4)))[0]<0x15a0df0+0x4564]
result['pc']=hex(u.reg_read(UC_ARM_REG_PC));result['invalid']=invalid
result['last_package_offsets']=[hex(a-0x80000+0x50) for a in trace]
result['output_nonzero_bytes']=sum(x!=0 for x in bytes(u.mem_read(OUT,0x8000)))
(ROOT/'emulation.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
