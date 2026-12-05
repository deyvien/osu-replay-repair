"""Bounded readers for legacy osu!stable databases and replay files.

References: https://osu.ppy.sh/wiki/en/Client/File_formats/osr_(file_format)
https://github.com/ppy/osu/wiki/Legacy-database-file-structure
"""
from dataclasses import dataclass
import datetime as dt
import lzma
import math
import re
import struct

TICK_MASK=(1<<62)-1
LOCAL_EPOCH=504911232000000000

class FormatError(ValueError): pass

class Reader:
    def __init__(self,data):self.data=data;self.pos=0
    def take(self,n):
        if n<0 or self.pos+n>len(self.data):raise FormatError(f'Truncated data at byte {self.pos}')
        result=self.data[self.pos:self.pos+n];self.pos+=n;return result
    def skip(self,n):self.take(n)
    def num(self,fmt):return struct.unpack('<'+fmt,self.take(struct.calcsize('<'+fmt)))[0]
    def count(self,maximum=1_000_000):
        n=self.num('i')
        if not 0<=n<=maximum:raise FormatError('Invalid entry count')
        return n
    def text(self):
        tag=self.num('B')
        if tag==0:return ''
        if tag!=11:raise FormatError('Invalid string marker')
        size=0
        for shift in range(0,35,7):
            part=self.num('B');size|=(part&127)<<shift
            if not part&128:break
        else:raise FormatError('Invalid string length')
        if size>4_000_000:raise FormatError('String exceeds size limit')
        return self.take(size).decode('utf-8')

def text(value):
    if not value:return b'\0'
    data=value.encode('utf-8');n=len(data);out=bytearray(b'\x0b')
    while n>=128:out.append((n&127)|128);n>>=7
    out.append(n);return bytes(out)+data

@dataclass(frozen=True)
class Score:
    mode:int
    version:int
    checksum:str
    player:str
    replay_hash:str
    hits:tuple
    score:int
    combo:int
    perfect:int
    mods:int
    ticks:int
    @property
    def key(self):return self.checksum.lower(),self.ticks&TICK_MASK
    @property
    def signature(self):return self.mode,self.player,self.replay_hash,self.hits,self.score,self.combo,self.perfect,self.mods
    @property
    def filename(self):return f'{self.checksum.lower()}-{(self.ticks&TICK_MASK)-LOCAL_EPOCH}.osr'
    @property
    def date(self):
        return (dt.datetime(1,1,1)+dt.timedelta(microseconds=(self.ticks&TICK_MASK)//10)).strftime('%Y-%m-%d %H:%M:%S')

def prefix(r):
    mode=r.num('B');version=r.num('i');checksum=r.text();player=r.text();digest=r.text()
    hits=tuple(r.num('H') for _ in range(6));score=r.num('I');combo=r.num('H');perfect=r.num('B');mods=r.num('I')
    life_at=r.pos;r.text();ticks_at=r.pos;ticks=r.num('Q')
    if mode not in range(4) or not re.fullmatch('[0-9a-fA-F]{32}',checksum):raise FormatError('Invalid game mode or map hash')
    if digest and not re.fullmatch('[0-9a-fA-F]{32}',digest):raise FormatError('Invalid replay hash')
    if perfect not in (0,1):raise FormatError('Invalid perfect flag')
    s=Score(mode,version,checksum,player,digest,hits,score,combo,perfect,mods,ticks)
    try:s.date
    except (OverflowError,ValueError):raise FormatError('Invalid replay date')
    return s,life_at,ticks_at

@dataclass
class Block:
    checksum:str
    key_bytes:bytes
    entries:list
    scores:list
    raw:bytes

def database(raw):
    if len(raw)>256*1024*1024:raise FormatError('scores.db exceeds size limit')
    r=Reader(raw);version=r.num('i')
    if not 20000101<=version<=20991231:raise FormatError('Unsupported scores.db version')
    blocks=[];total=0
    for _ in range(r.count()):
        start=r.pos;checksum=r.text();key_bytes=raw[start:r.pos];n=r.count();entries=[];scores=[];total+=n
        if total>1_000_000:raise FormatError('Too many scores')
        for _ in range(n):
            begin=r.pos;s,_,_=prefix(r)
            if s.checksum.lower()!=checksum.lower():raise FormatError('Score stored under the wrong map')
            if r.num('i')!=-1:raise FormatError('Unexpected replay payload inside scores.db')
            r.num('q')
            if s.mods&(1<<23):r.num('d')
            entries.append(raw[begin:r.pos]);scores.append(s)
        blocks.append(Block(checksum,key_bytes,entries,scores,raw[start:r.pos]))
    if r.pos!=len(raw):raise FormatError('Unrecognised trailing scores.db data')
    return version,blocks

def replay(raw,validate_inputs=True):
    if len(raw)>64_000_000:raise FormatError('Replay exceeds file size limit')
    r=Reader(raw);s,life,ticks=prefix(r);compressed=r.take(r.count(64_000_000))
    remaining=len(raw)-r.pos;extra=8 if s.mods&(1<<23) else 0
    if remaining==8+extra and s.version>=20140721:online=r.take(8)
    elif remaining==4+extra and 20121008<=s.version<20140721:online=struct.pack('<q',r.num('i'))
    elif remaining==extra and s.version<20121008:online=struct.pack('<q',0)
    else:raise FormatError('Unsupported replay suffix/version')
    suffix=online+r.take(extra)
    if r.pos!=len(raw):raise FormatError('Unrecognised replay data')
    if validate_inputs:
        decoder=lzma.LZMADecompressor(memlimit=256*1024*1024)
        decoded=decoder.decompress(compressed,max_length=128*1024*1024)
        if not decoder.eof or decoder.unused_data:raise FormatError('Truncated or oversized replay inputs')
        frames=0
        for item in decoded.decode('ascii').split(','):
            if not item:continue
            fields=item.split('|')
            if len(fields)!=4:raise FormatError('Invalid replay frame')
            delta=int(fields[0]);x=float(fields[1]);y=float(fields[2]);int(fields[3])
            if not math.isfinite(x) or not math.isfinite(y):raise FormatError('Non-finite replay frame')
            if delta!=-12345:frames+=1
        if not frames:raise FormatError('Replay has no input frames')
    entry=raw[:life]+b'\0'+raw[ticks:ticks+8]+struct.pack('<i',-1)+suffix
    return s,entry

def map_labels(path):
    """Optional local titles; unknown database versions fall back to hashes."""
    r=Reader(path.read_bytes());version=r.num('i');r.count();r.skip(9);r.text();n=r.count();result={}
    if not 20000101<=version<=20991231:raise FormatError('Unknown osu!.db version')
    for _ in range(n):
        if version<20191106:r.count(100_000_000)
        fields=[r.text() for _ in range(7)];checksum=r.text();r.text()
        r.skip(15+(4 if version<20140609 else 16)+8)
        if version>=20140609:
            for _ in range(4):r.skip(r.count(100_000)*(10 if version>=20250107 else 14))
        r.skip(12);r.skip(r.count()*17);r.skip(23);r.text();r.text();r.skip(2);r.text();r.skip(10);r.text();r.skip(18 if version>=20140609 else 20)
        result[checksum.lower()]=f'{fields[1] or fields[0]} — {fields[3] or fields[2]} [{fields[5]}]'
    r.skip(4)
    if r.pos!=len(r.data):raise FormatError('Unknown osu!.db layout')
    return result
