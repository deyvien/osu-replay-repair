# osu! Replay Repair

A standalone Windows app that restores missing local replay entries in **osu!stable's `scores.db`**. It supports replay headers for osu!, taiko, catch, and mania. It does not need the Practice Client, OBS, an API key, or a Python installation when using the packaged executable.

**[Download OsuReplayRepair.exe](https://github.com/deyvien/osu-replay-repair/releases/latest/download/OsuReplayRepair.exe)** and run it directly. No installation or extraction is required. A ZIP with documentation and license files is also available on the [release page](https://github.com/deyvien/osu-replay-repair/releases/latest).

## Use

1. Run **OsuReplayRepair.exe**. Choose a location for backups first.
2. Select your osu!stable installation: the folder containing `scores.db` and `Data`.
3. Close osu! normally and keep it closed. Click **Back up & scan**.
4. The app copies **scores.db and the entire Data folder**, verifies the copy, and lists missing entries as it scans. Expand a map to inspect its replays. Check **Issues** for skipped or conflicting files.
5. Click **Update scores.db** when ready. The repair bar counts completed affected maps; the database is replaced only after preparation and validation finish.
6. When the app reports completion, start osu!. The backup folder contains a manifest and scan/repair reports.

Backing up the complete Data folder can take time and requires that much additional disk space. The original Data files are never edited. Partial backups retain `INCOMPLETE.txt` and cannot be used for repair. Use a destination outside the osu installation and outside any linked Data target.

## What it repairs

- Entire map groups missing from the index.
- Missing older/local entries in map groups that already exist.
- Existing score entries retain their original bytes; rescanning an unchanged repaired installation does not add duplicates.

Only valid, canonically named local `.osr` files in **Data/r** are indexed. The app verifies missing replay input streams before proposing them. Unknown formats, damaged files, filename mismatches, and conflicts with existing entries are reported and skipped. It does not rename, synthesize, redownload, or modify replays. It cannot recover deleted replay files or make a replay appear under a different beatmap revision: osu! requires the exact beatmap hash.

Map names are read from the optional local `osu!.db`. If its layout is unsupported or a map is absent, the map hash is shown instead. Repair does not depend on title lookup. This is a stable database utility, not a lazer database editor.

Linked subfolders/files inside Data are refused rather than silently omitted from a backup. A linked Data root is supported with an external backup destination. Source or backup changes invalidate the repair plan; start a fresh backup and scan in that case.

## Recovery

With osu! closed, copy the backup's `scores.db` back to the original installation if you want to undo the repair. Keep the backup until you have checked the results in osu!. Data/r is unchanged by repair, so restoring Data is normally unnecessary. The complete Data copy is retained as requested.

## Build from source

Requires Windows and Python 3.11+ with Tkinter.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-build.txt
.venv\Scripts\python -m unittest -v test_repair
.venv\Scripts\python build.py
dist\OsuReplayRepair.exe --self-test packaged-test.json
```

`build.py` produces a single-file Windows executable and a release ZIP with this README and the application and bundled-runtime licenses. The executable is currently unsigned. Build artifacts, backups, private scans, and machine-specific files must not be committed.

For a read-only audit:

```powershell
python app.py --audit "C:\path\to\osu!" --report audit.json
```

There is deliberately no command-line write switch. Database replacement requires the GUI's explicit **Update scores.db** action. Automated tests use generated data in temporary directories.

## GitHub distribution

The included GitHub Actions workflow builds and tests the Windows executable. Push a `v*` tag to publish a release containing the ZIP and SHA-256 checksums. Publishing a repository/release is a separate action from building locally.

## Format references

- [osu! replay format](https://osu.ppy.sh/wiki/en/Client/File_formats/osr_(file_format))
- [Legacy database structure](https://github.com/ppy/osu/wiki/Legacy-database-file-structure)
- [Upstream legacy replay decoder](https://github.com/ppy/osu/blob/master/osu.Game/Scoring/Legacy/LegacyScoreDecoder.cs), including historical online-score-ID widths.

The implementation adapts the locally verified Practice Timeline repair workflow into an independent application.
