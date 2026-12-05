from pathlib import Path
import hashlib
import importlib.metadata
import shutil
import subprocess
import sys
import zipfile

root=Path(__file__).resolve().parent
licenses=root/'build-licenses';licenses.mkdir(exist_ok=True)
shutil.copy2(root/'licenses/Tcl.txt',licenses/'Tcl.txt')
shutil.copy2(Path(sys.base_prefix)/'LICENSE.txt',licenses/'Python.txt')
shutil.copy2(Path(sys.base_prefix)/'tcl/tk8.6/license.terms',licenses/'Tk.txt')
package=importlib.metadata.distribution('pyinstaller')
license_file=next(f for f in package.files if str(f).endswith('licenses/COPYING.txt'))
shutil.copy2(package.locate_file(license_file),licenses/'PyInstaller.txt')
subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--clean','--onefile','--windowed','--name','OsuReplayRepair','--hidden-import','selftest','--add-data',str(licenses)+';licenses',str(root/'app.py')],cwd=root,check=True)
dist=root/'dist';exe=dist/'OsuReplayRepair.exe';archive=dist/'OsuReplayRepair-0.1.1-windows-x64.zip'
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
    z.write(exe,exe.name)
    for name in ('README.md','LICENSE'):z.write(root/name,name)
    for path in sorted(licenses.iterdir()):z.write(path,'licenses/'+path.name)
(dist/'SHA256SUMS.txt').write_text(''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n' for p in (exe,archive)),encoding='ascii')
print(archive)
