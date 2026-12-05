"""Backup, audit and atomic repair. No live writes happen during scanning."""
from dataclasses import dataclass,field
from pathlib import Path
import csv
import datetime as dt
import hashlib
import io
import json
import lzma
import os
import shutil
import stat
import struct
import subprocess
import tempfile
import uuid
from formats import database,replay,text,map_labels

class Cancelled(Exception):pass

def check(cancel):
    if cancel and cancel.is_set():raise Cancelled('Cancelled; scores.db was not replaced.')

def emit(callback,kind,**values):
    if callback:callback(dict(kind=kind,**values))

def assert_osu_closed():
    if os.name!='nt':return
    result=subprocess.run(['tasklist','/FO','CSV','/NH'],capture_output=True,text=True,creationflags=0x08000000,check=True)
    if any(row and row[0].lower() in ('osu!.exe','osu.exe') for row in csv.reader(io.StringIO(result.stdout))):
        raise RuntimeError('Close osu! normally, then try again. It must stay closed through backup and update.')

def digest(path,cancel=None):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while chunk:=f.read(1024*1024):check(cancel);h.update(chunk)
    return h.hexdigest()

def inventory(root,cancel=None):
    result={};directories=['Data']
    if not (root/'scores.db').is_file() or not (root/'Data').is_dir():
        raise ValueError('Select the osu!stable folder containing scores.db and Data.')
    def add(path):
        check(cancel);s=path.lstat()
        if stat.S_ISLNK(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400:
            raise ValueError(f'Linked files/folders inside the backup source are unsupported: {path}')
        if not stat.S_ISREG(s.st_mode):raise ValueError(f'Unsupported file: {path}')
        result[path.relative_to(root).as_posix()]=(s.st_size,s.st_mtime_ns)
    add(root/'scores.db')
    for directory,folders,files in os.walk(root/'Data',followlinks=False,onerror=lambda e:(_ for _ in ()).throw(e)):
        check(cancel)
        folders.sort();files.sort()
        for name in folders:
            p=Path(directory)/name;s=p.lstat()
            if stat.S_ISLNK(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400:raise ValueError(f'Linked Data subfolder unsupported: {p}')
            directories.append(p.relative_to(root).as_posix())
        for name in files:add(Path(directory)/name)
    return result,directories

@dataclass
class Backup:
    root:Path
    folder:Path
    files:dict
    directories:list

def backup(root,destination,callback=None,cancel=None,closed_guard=assert_osu_closed):
    root=Path(root).resolve();destination=Path(destination).resolve()
    if destination==root or destination.is_relative_to(root):raise ValueError('Choose a backup location outside the osu! folder.')
    # A Data root junction is a valid explicitly selected source; destinations
    # inside its resolved target would recurse into the backup itself.
    data_target=(root/'Data').resolve()
    if destination==data_target or destination.is_relative_to(data_target):raise ValueError('Backup location must be outside the Data source.')
    closed_guard();emit(callback,'phase',text='Counting backup files…')
    files,dirs=inventory(root,cancel);total=sum(s[0] for s in files.values())
    destination.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(destination).free<total+16*1024*1024:raise OSError('Not enough free space for the full backup.')
    stamp=dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    folder=destination/f'OsuReplayRepair-{stamp}-{uuid.uuid4().hex[:8]}';folder.mkdir()
    (folder/'INCOMPLETE.txt').write_text('Backup is incomplete until manifest.json exists and this marker is removed.\n')
    for name in dirs:(folder/name).mkdir(parents=True,exist_ok=True)
    manifest={};done=0
    for name,(size,mtime) in files.items():
        check(cancel);src=root/name;dst=folder/name;h=hashlib.sha256()
        with src.open('rb') as a,dst.open('xb') as b:
            while chunk:=a.read(1024*1024):
                check(cancel);b.write(chunk);h.update(chunk);done+=len(chunk)
                emit(callback,'progress',phase='Backup',done=done,total=total,text=name)
            b.flush();os.fsync(b.fileno())
        shutil.copystat(src,dst)
        if digest(dst,cancel)!=h.hexdigest():raise OSError(f'Backup verification failed: {name}')
        if (src.stat().st_size,src.stat().st_mtime_ns)!=(size,mtime):raise RuntimeError('Source changed during backup. Start a new backup.')
        manifest[name]=dict(size=size,mtime_ns=mtime,sha256=h.hexdigest())
    closed_guard()
    if inventory(root,cancel)!=(files,dirs):raise RuntimeError('Source contents changed during backup. Start again.')
    payload=dict(schema=1,source=str(root),created_utc=dt.datetime.now(dt.timezone.utc).isoformat(),directories=dirs,files=manifest)
    (folder/'manifest.json').write_text(json.dumps(payload,indent=2),encoding='utf-8');(folder/'INCOMPLETE.txt').unlink()
    emit(callback,'backup',path=str(folder),files=len(files),bytes=total)
    return Backup(root,folder,manifest,dirs)

@dataclass
class Plan:
    root:Path
    original:bytes
    version:int
    blocks:list
    additions:dict=field(default_factory=dict)
    rows:list=field(default_factory=list)
    issues:list=field(default_factory=list)
    replay_hashes:dict=field(default_factory=dict)
    @property
    def count(self):return sum(len(v) for v in self.additions.values())

def scan(root,callback=None,cancel=None):
    """Read-only; may also be used without backup for an audit."""
    root=Path(root).resolve();raw=(root/'scores.db').read_bytes();version,blocks=database(raw);plan=Plan(root,raw,version,blocks)
    indexed={}
    for b in blocks:
        for s in b.scores:indexed.setdefault(s.key,[]).append(s.signature)
    labels={}
    if (root/'osu!.db').exists():
        try:labels=map_labels(root/'osu!.db')
        except (OSError,ValueError,struct.error) as error:
            plan.issues.append(dict(file='osu!.db',reason=f'Map names unavailable; hashes are still scanned: {error}'))
    paths=sorted((root/'Data'/'r').rglob('*'),key=lambda p:str(p).lower()) if (root/'Data'/'r').exists() else []
    paths=[p for p in paths if p.is_file() and p.suffix.lower()=='.osr']
    seen={};affected={}
    for i,path in enumerate(paths):
        check(cancel)
        try:
            if path.stat().st_size>64_000_000:raise ValueError('Replay exceeds file size limit')
            data=path.read_bytes();score,entry=replay(data,validate_inputs=False)
            if path.name.casefold()!=score.filename.casefold() or path.parent!=root/'Data'/'r':
                raise ValueError('Non-canonical Data/r filename/location; left unchanged to avoid indexing a file osu cannot locate')
            if score.key in indexed:
                if score.signature not in indexed[score.key]:raise ValueError('Conflicts with an existing entry for this map and timestamp')
                continue
            if score.key in seen:
                if seen[score.key]!=entry:raise ValueError('Conflicting replay files for the same timestamp')
                continue
            replay(data,validate_inputs=True);seen[score.key]=entry
            key=score.checksum.lower();plan.additions.setdefault(key,[]).append(entry)
            plan.replay_hashes[path.relative_to(root).as_posix()]=hashlib.sha256(data).hexdigest()
            row=dict(checksum=key,map=labels.get(key,key),mode=('osu!','taiko','catch','mania')[score.mode],player=score.player,score=score.score,date=score.date,file=path.name)
            plan.rows.append(row);affected[key]=affected.get(key,0)+1
            emit(callback,'missing',**row,map_count=affected[key],affected_maps=len(affected),missing_replays=plan.count)
        except (OSError,ValueError,lzma.LZMAError,OverflowError,struct.error) as error:
            issue=dict(file=str(path.relative_to(root)),reason=str(error));plan.issues.append(issue);emit(callback,'issue',**issue)
        finally:emit(callback,'progress',phase='Scan',done=i+1,total=len(paths),text=path.name)
    if (root/'scores.db').read_bytes()!=raw:raise RuntimeError('scores.db changed during scanning; scan again with osu closed.')
    emit(callback,'scanned',affected_maps=len(plan.additions),missing_replays=plan.count,issues=len(plan.issues))
    return plan

def verify_snapshot(saved,callback=None,cancel=None):
    files,dirs=inventory(saved.root,cancel)
    expected={k:(v['size'],v['mtime_ns']) for k,v in saved.files.items()}
    if files!=expected or sorted(dirs)!=sorted(saved.directories):raise RuntimeError('osu files changed since backup. Start a new backup and scan.')
    for i,(name,value) in enumerate(saved.files.items()):
        check(cancel)
        if digest(saved.root/name,cancel)!=value['sha256']:raise RuntimeError(f'Source changed since backup: {name}')
        if digest(saved.folder/name,cancel)!=value['sha256']:raise RuntimeError(f'Backup was changed or damaged: {name}')
        emit(callback,'progress',phase='Verify',done=i+1,total=len(saved.files),text=name)

def prepare(plan,callback=None,cancel=None):
    pending=dict(plan.additions);parts=[];done=0;total=len(pending)
    for block in plan.blocks:
        check(cancel);extra=pending.pop(block.checksum.lower(),None)
        if not extra:parts.append(block.raw);continue
        parts.append(block.key_bytes+struct.pack('<i',len(block.entries)+len(extra))+b''.join(block.entries+extra));done+=1
        emit(callback,'progress',phase='Repair',done=done,total=total,text=block.checksum)
    for checksum,entries in pending.items():
        check(cancel);parts.append(text(checksum)+struct.pack('<i',len(entries))+b''.join(entries));done+=1
        emit(callback,'progress',phase='Repair',done=done,total=total,text=checksum)
    result=struct.pack('<ii',plan.version,len(parts))+b''.join(parts);_,parsed=database(result)
    for old,new in zip(plan.blocks,parsed):
        if old.key_bytes!=new.key_bytes or new.entries[:len(old.entries)]!=old.entries:raise RuntimeError('Existing entry preservation check failed')
    if sum(len(b.entries) for b in parsed)!=sum(len(b.entries) for b in plan.blocks)+plan.count:raise RuntimeError('Repaired entry count is incorrect')
    return result

def apply(plan,saved,callback=None,cancel=None,closed_guard=assert_osu_closed):
    if not plan.count:raise ValueError('No missing entries to update.')
    if saved.root!=plan.root:raise ValueError('Backup belongs to another osu installation.')
    closed_guard();verify_snapshot(saved,callback,cancel)
    if hashlib.sha256(plan.original).hexdigest()!=saved.files['scores.db']['sha256']:raise RuntimeError('Scan does not match this backup.')
    for name,value in plan.replay_hashes.items():
        if saved.files.get(name,{}).get('sha256')!=value:raise RuntimeError('Replay scan does not match the verified backup.')
    result=prepare(plan,callback,cancel);path=plan.root/'scores.db'
    fd,temporary=tempfile.mkstemp(prefix='.scores-repair-',suffix='.tmp',dir=plan.root)
    try:
        with os.fdopen(fd,'wb') as f:f.write(result);f.flush();os.fsync(f.fileno())
        if Path(temporary).read_bytes()!=result:raise OSError('Prepared database failed verification')
        check(cancel);closed_guard()
        if path.read_bytes()!=plan.original:raise RuntimeError('scores.db changed before replacement; update refused.')
        # Recheck names/stats at the commit boundary as well as verified hashes.
        if inventory(saved.root,cancel)[0]!={k:(v['size'],v['mtime_ns']) for k,v in saved.files.items()}:
            raise RuntimeError('Source changed while preparing the update; update refused.')
        emit(callback,'committing');os.replace(temporary,path)
    finally:
        if Path(temporary).exists():Path(temporary).unlink()
    if path.read_bytes()!=result:raise RuntimeError(f'Database changed after replacement. Backup remains at {saved.folder}')
    report=dict(updated_utc=dt.datetime.now(dt.timezone.utc).isoformat(),maps=len(plan.additions),added=plan.count,before_sha256=hashlib.sha256(plan.original).hexdigest(),after_sha256=hashlib.sha256(result).hexdigest(),backup=str(saved.folder),existing_entries_preserved=True,replays_modified=False,issues=plan.issues)
    try:(saved.folder/'repair-report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    except OSError as error:report['report_warning']=str(error)
    emit(callback,'complete',**report);return report
