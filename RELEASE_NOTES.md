First standalone Windows release of osu! Replay Repair.

- Choose a backup location, then the osu!stable installation.
- Back up and verify scores.db and the entire Data folder.
- Review missing replay entries grouped by map as scanning progresses.
- Restore missing index entries with an explicit Update scores.db action.
- Preserve existing entries and replay files; reject stale or damaged backups and conflicting data.
- Track backup/scan progress separately from completed affected maps during repair.

Download **OsuReplayRepair.exe** below and run it directly—no installation or extraction required. A ZIP with documentation and licenses is also available. Python and the Practice Client are not required. Keep osu! closed during backup and repair. The executable is unsigned.

Validation includes 14 backend safety tests and a packaged GUI test that performs backup, scan, repair, and an idempotent second scan using generated fixtures. See the README for supported formats, skipped-file reporting, and recovery instructions.
