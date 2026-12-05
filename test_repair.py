import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch
import repair
from formats import database,replay,FormatError,text
from fixtures import make_replay,make_database,populate

class RepairTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.base=Path(self.temp.name);self.root=self.base/'osu';self.raw=populate(self.root);self.guard=lambda:None
    def tearDown(self):self.temp.cleanup()
    def backup(self,**kwargs):return repair.backup(self.root,self.base/'backups',closed_guard=self.guard,**kwargs)
    def test_full_backup_repair_preserves_bytes_and_is_idempotent(self):
        saved=self.backup();before=(self.root/'scores.db').read_bytes();plan=repair.scan(self.root);events=[]
        self.assertEqual((plan.count,len(plan.additions)),(2,2));self.assertTrue((saved.folder/'Data/empty').is_dir())
        result=repair.apply(plan,saved,events.append,closed_guard=self.guard)
        self.assertEqual(result['added'],2);self.assertEqual(repair.scan(self.root).count,0)
        self.assertEqual((saved.folder/'scores.db').read_bytes(),before)
        self.assertEqual(database((self.root/'scores.db').read_bytes())[1][0].entries[0],database(before)[1][0].entries[0])
        for path in (self.root/'Data').rglob('*'):
            if path.is_file():self.assertEqual(path.read_bytes(),(saved.folder/path.relative_to(self.root)).read_bytes())
        progress=[e for e in events if e.get('phase')=='Repair'];self.assertEqual([e['done'] for e in progress],[1,2]);self.assertTrue(all(e['total']==2 for e in progress))
    def test_all_modes_and_legacy_suffixes(self):
        for mode in range(4):
            s,e=replay(make_replay(mode=mode));self.assertEqual(s.mode,mode);self.assertEqual(database(struct.pack('<ii',20261118,1)+text(s.checksum)+struct.pack('<i',1)+e)[1][0].scores[0],s)
        for version,tail in [(20120101,0),(20130101,4)]:self.assertEqual(replay(make_replay(version=version,tail_bytes=tail))[0].version,version)
        replay(make_replay(mods=1<<23))
    def test_corrupt_and_misnamed_replays_reported(self):
        (self.root/'Data/r/broken.osr').write_bytes(b'bad')
        s,_=replay(self.raw[1]);bad=bytearray(self.raw[1]);bad[-30]^=255;(self.root/'Data/r'/s.filename).write_bytes(bad)
        (self.root/'Data/r/wrong-name.osr').write_bytes(make_replay(checksum='d'*32))
        plan=repair.scan(self.root);self.assertEqual(plan.count,1);self.assertEqual(len(plan.issues),3)
    def test_conflicting_index_is_not_overwritten(self):
        (self.root/'scores.db').write_bytes(make_database([make_replay(score=123)]));plan=repair.scan(self.root)
        self.assertEqual(plan.count,2);self.assertEqual(len(plan.issues),1)
    def test_changed_source_rejects_apply(self):
        saved=self.backup();plan=repair.scan(self.root);before=(self.root/'scores.db').read_bytes()
        (self.root/'Data/cache.bin').write_bytes(b'changed')
        with self.assertRaises(RuntimeError):repair.apply(plan,saved,closed_guard=self.guard)
        self.assertEqual((self.root/'scores.db').read_bytes(),before)
    def test_damaged_backup_rejects_apply(self):
        saved=self.backup();plan=repair.scan(self.root);(saved.folder/'Data/cache.bin').write_bytes(b'broken')
        with self.assertRaises(RuntimeError):repair.apply(plan,saved,closed_guard=self.guard)
    def test_changed_database_before_commit_rejects_apply(self):
        saved=self.backup();plan=repair.scan(self.root);calls=[];replacement=make_database(self.raw)
        def guard():
            calls.append(1)
            if len(calls)==2:(self.root/'scores.db').write_bytes(replacement)
        with self.assertRaises(RuntimeError):repair.apply(plan,saved,closed_guard=guard)
        self.assertEqual((self.root/'scores.db').read_bytes(),replacement)
    def test_failed_atomic_replace_preserves_original(self):
        saved=self.backup();plan=repair.scan(self.root);before=(self.root/'scores.db').read_bytes()
        with patch.object(repair.os,'replace',side_effect=PermissionError('locked')):
            with self.assertRaises(PermissionError):repair.apply(plan,saved,closed_guard=self.guard)
        self.assertEqual((self.root/'scores.db').read_bytes(),before);self.assertFalse(list(self.root.glob('.scores-repair-*')))
    def test_cancel_before_commit(self):
        saved=self.backup();plan=repair.scan(self.root);cancel=threading.Event();before=(self.root/'scores.db').read_bytes()
        def event(e):
            if e.get('phase')=='Repair':cancel.set()
        with self.assertRaises(repair.Cancelled):repair.apply(plan,saved,event,cancel,self.guard)
        self.assertEqual((self.root/'scores.db').read_bytes(),before)
    def test_cancel_backup_keeps_incomplete_marker(self):
        cancel=threading.Event()
        def event(e):
            if e.get('phase')=='Backup':cancel.set()
        with self.assertRaises(repair.Cancelled):self.backup(callback=event,cancel=cancel)
        self.assertEqual(len(list((self.base/'backups').glob('*/INCOMPLETE.txt'))),1)
    def test_running_osu_guard_and_nested_destination(self):
        def running():raise RuntimeError('Close osu')
        with self.assertRaises(RuntimeError):repair.backup(self.root,self.base/'b',closed_guard=running)
        with self.assertRaises(ValueError):repair.backup(self.root,self.root/'Data/backups',closed_guard=self.guard)
    def test_unknown_database_or_replay_tail_is_rejected(self):
        with self.assertRaises(FormatError):database((self.root/'scores.db').read_bytes()+b'unknown')
        with self.assertRaises(FormatError):replay(self.raw[0]+b'unknown')
    def test_zero_entries_no_write(self):
        (self.root/'scores.db').write_bytes(make_database(self.raw));saved=self.backup();plan=repair.scan(self.root)
        self.assertEqual(plan.count,0)
        with self.assertRaises(ValueError):repair.apply(plan,saved,closed_guard=self.guard)
    def test_empty_db_and_duplicate_map_blocks(self):
        (self.root/'scores.db').write_bytes(make_database());self.assertEqual(repair.scan(self.root).count,3)
        raw=make_database(self.raw[:1]);empty=text('a'*32)+struct.pack('<i',0)
        (self.root/'scores.db').write_bytes(struct.pack('<ii',20261118,2)+raw[8:]+empty)
        saved=self.backup();plan=repair.scan(self.root);repair.apply(plan,saved,closed_guard=self.guard)
        self.assertEqual(repair.scan(self.root).count,0)

if __name__=='__main__':unittest.main()
