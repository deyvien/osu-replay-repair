"""Frozen-app UI smoke test: generated data in a temporary folder only."""
import json
from pathlib import Path
import tempfile
import time
import tkinter as tk
from fixtures import populate
import repair

def run(output):
    from app import App
    with tempfile.TemporaryDirectory(prefix='osu-replay-repair-test-') as tmp:
        base=Path(tmp);source=base/'osu';populate(source)
        root=tk.Tk();root.withdraw();app=App(root,auto_prompt=False,closed_guard=lambda:None)
        app.backup_path.set(str(base/'backup'));app.osu_path.set(str(source));app.invalidate();app.start_scan()
        def finish():
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                root.update()
                if app.worker and not app.worker.is_alive() and app.events.empty():return
                time.sleep(.01)
            raise TimeoutError('UI worker failed to finish')
        finish();assert app.plan and app.plan.count==2,app.status.get()
        assert len(app.tree.get_children())==2
        assert str(app.update_button['state'])=='normal'
        app.start_update();finish()
        assert repair.scan(source).count==0,app.status.get()
        assert str(app.update_button['state'])=='disabled'
        result=dict(passed=True,missing_maps=2,restored_replays=2,backup_verified=True,second_scan_missing=0,status=app.status.get())
        root.destroy();Path(output).write_text(json.dumps(result,indent=2),encoding='utf-8')
