import struct, unittest
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
from unicorn.arm_const import *
ROOT=Path(__file__).resolve().parent
ENTRY=0x367558+0x7ffb0
class HelperTests(unittest.TestCase):
 def run_case(self,table,mono,custom):
  code=(ROOT/'build/film_helper.bin').read_bytes()
  u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);u.mem_map(ENTRY&~4095,4096);u.mem_write(ENTRY,code)
  u.mem_map(0x40000000,0x10000)
  p=0x40001000;obj=0x40002000;sp=0x4000f000;ret=0x4000ff00
  original=bytearray(0xa0);original[0]=custom;original[0x20]=mono
  struct.pack_into('<I',original,0x2c,table)
  struct.pack_into('<9h',original,2,16384,0,0,0,16384,0,0,0,16384)
  u.mem_write(p,bytes(original));u.mem_write(obj,struct.pack('<I',0x12345678))
  registers=[UC_ARM_REG_R1,UC_ARM_REG_R3,UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_R7]
  values=[0x1111,0x3333,0x4444,obj,0x6666,p]
  for r,v in zip(registers,values):u.reg_write(r,v)
  u.reg_write(UC_ARM_REG_SP,sp);u.reg_write(UC_ARM_REG_LR,ret|1)
  u.emu_start(ENTRY|1,ret,count=500)
  self.assertEqual(u.reg_read(UC_ARM_REG_PC),ret)
  self.assertEqual(u.reg_read(UC_ARM_REG_SP),sp)
  self.assertEqual([u.reg_read(r) for r in registers],values)
  self.assertEqual(u.reg_read(UC_ARM_REG_R0),0x12345678)
  self.assertEqual(u.reg_read(UC_ARM_REG_R2),p)
  result=bytes(u.mem_read(p,0xa0))
  if table==0x15a0df0 and mono==0 and custom==0:
   self.assertEqual(result[0],1)
   self.assertEqual(struct.unpack_from('<9h',result,2),(16257,478,48,139,16192,53,137,462,15457))
   self.assertEqual(result[1:2],original[1:2]);self.assertEqual(result[20:],original[20:])
  else:self.assertEqual(result,bytes(original))
 def test_guards_and_registers(self):
  for table in (0x15a0df0,0x15a5354,0x15a98b8,0x15ade1c,0x15b2380,0x15b68e4,0):
   for mono in (0,1):
    for custom in (0,1):
     with self.subTest(table=hex(table),mono=mono,custom=custom):self.run_case(table,mono,custom)
if __name__=='__main__':unittest.main()
