"""Compile the standalone J5 colour helper without any camera files."""
import struct
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def require(condition, message):
    if not condition:
        raise ValueError(message)

def compile_helper():
    BUILD=ROOT/'build';BUILD.mkdir(exist_ok=True)
    subprocess.run(['clang','--target=armv5te-none-eabi','-c',str(ROOT/'film_helper.s'),'-o',str(BUILD/'film_helper.o')],check=True)
    elf=(BUILD/'film_helper.o').read_bytes()
    require(elf[:6]==b'\x7fELF\x01\x01', 'Expected little-endian ELF32')
    shoff=struct.unpack_from('<I',elf,32)[0]; entsize,count,names=struct.unpack_from('<HHH',elf,46)
    sections=[struct.unpack_from('<10I',elf,shoff+i*entsize) for i in range(count)]
    namesec=sections[names]; strings=elf[namesec[4]:namesec[4]+namesec[5]]
    helper=None
    for s in sections:
     name=strings[s[0]:].split(b'\0')[0]
     if name==b'.text':helper=elf[s[4]:s[4]+s[5]]
     if s[1] in (4,9) and s[5]:raise ValueError('Unresolved assembly relocations')
    require(helper and len(helper)<=0x367606-0x367558, 'Helper exceeds diagnostic code arena')
    (BUILD/'film_helper.bin').write_bytes(helper)
    return helper

if __name__ == "__main__":
    compile_helper()
