"""Synthetic fixtures only. No personal replay content is distributed."""
import lzma
import struct
from formats import text,replay

def make_replay(checksum='a'*32,ticks=638700000000000000,mode=3,score=900000,version=20261118,mods=0,tail_bytes=8):
    compressed=lzma.compress(b'0|0|0|0,1000|1|0|1,100|0|0|0,-12345|0|0|42,',format=lzma.FORMAT_ALONE)
    prefix=struct.pack('<Bi',mode,version)+text(checksum)+text('Test player')+text('b'*32)+struct.pack('<6HIHBI',50,2,1,100,3,0,score,99,0,mods)+text('0|1,1000|1,')+struct.pack('<Qi',ticks,len(compressed))
    tail=struct.pack('<q' if tail_bytes==8 else '<i',123) if tail_bytes else b''
    if mods&(1<<23):tail+=struct.pack('<d',.95)
    return prefix+compressed+tail

def make_database(replays=()):
    groups={}
    for raw in replays:
        s,e=replay(raw);groups.setdefault(s.checksum,[]).append(e)
    return struct.pack('<ii',20261118,len(groups))+b''.join(text(k)+struct.pack('<i',len(v))+b''.join(v) for k,v in groups.items())

def populate(root):
    (root/'Data/r').mkdir(parents=True);(root/'Data/empty').mkdir();(root/'Data/cache.bin').write_bytes(b'Preserve me\0'*100)
    originals=[make_replay(),make_replay(ticks=638700000010000000),make_replay(checksum='c'*32,mode=1)]
    for raw in originals:
        s,_=replay(raw);(root/'Data/r'/s.filename).write_bytes(raw)
    (root/'scores.db').write_bytes(make_database(originals[:1]));return originals
