from pathlib import Path
import hashlib
import subprocess
import sys
import zipfile

root=Path(__file__).resolve().parent
subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--clean','--onefile','--windowed','--name','OsuReplayRepair','--hidden-import','selftest',str(root/'app.py')],cwd=root,check=True)
dist=root/'dist';exe=dist/'OsuReplayRepair.exe';archive=dist/'OsuReplayRepair-0.1.0-windows-x64.zip'
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
    z.write(exe,exe.name)
    for name in ('README.md','LICENSE'):z.write(root/name,name)
(dist/'SHA256SUMS.txt').write_text(''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n' for p in (exe,archive)),encoding='ascii')
print(archive)
