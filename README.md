# X-Plane 12 AIRAC Updater & Manager

One AIRAC `.zip` → correct X-Plane 12 install paths, automatic backups, cycle tracking.
Native Python desktop app (tkinter). No browser, no installer, no runtime packages.

## Download (Windows)

No install and no Python needed:
[XP12-AIRAC-Manager.exe](https://github.com/Dukers-hub/XP12-AIRAC-Manager/releases/latest/download/XP12-AIRAC-Manager.exe)
(about 18 MB). Release notes and older files are on the
[Releases page](https://github.com/Dukers-hub/XP12-AIRAC-Manager/releases).
The app is not code-signed, so Windows SmartScreen can show a warning: choose
**More info**, then **Run anyway**.

| File | Purpose |
|---|---|
| `XP12-AIRAC-Manager.py` | the app (GUI and `--scan` mode) |
| `make_icon.py` | creates `app_icon.ico` with `struct` and `zlib` only |
| `build_exe.bat` | Windows build → `dist\XP12-AIRAC-Manager.exe` |
| `build_app.sh` | macOS build → `.app`, Linux build → one binary |
| `targets.json` | optional aircraft rules, next to the app |
| `targets.example.json` | annotated template for `targets.json` |

```
python XP12-AIRAC-Manager.py          # start the app
python XP12-AIRAC-Manager.py --scan "C:\Downloads\airac_2501.zip"
./build_app.sh                        # macOS / Linux build
```

---

## 1. How the reference project maps to X-Plane 12

The design comes from [monkeysrules/MSFS24-Airac-updater](https://github.com/monkeysrules/MSFS24-Airac-updater):
a single-file tkinter app with a library panel, a hero stats bar, a target checklist,
a log console, per-target backups and filename-based cycle detection.

| Reference (MSFS 2024) | This app (X-Plane 12) |
|---|---|
| One large zipped AIRAC → `Community\...` per add-on | One zipped AIRAC → `Custom Data/` and aircraft folders |
| Hardcoded `DEFAULT_AIRCRAFT` list with Community paths | Declarative `DEFAULT_REGISTRY` of file-signature rules + destinations |
| Cycle read from the zip file name | `cycle_info.txt` (packaged and installed), then `earth_nav.dat` header, then names |
| `*_backup_<cycle>_<timestamp>` created with `shutil.copytree` | Same backup naming, plus same-second collision suffixes |
| Aircraft cards with INSTALLED vs TARGET cycle | Grouped checklist rows with INSTALLED vs TARGET cycle |
| Copies files, then touches `layout.json` | Stages, verifies, cleans old cycle files, then merges |
| `MSFS24-AIRAC-Manager.py` + `build_exe.bat` | `XP12-AIRAC-Manager.py` + `build_exe.bat` |

One difference is deliberate: MSFS needs a fixed list of add-on folder names.
X-Plane 12 uses the same navdata formats in many folders, so packages are classified
by **what is inside them**, not by their zip name. The app also checks which aircraft
are really installed in `<XP12>/Aircraft/`.

---

## 2. Supported targets

| Target | Detected by | Installed to |
|---|---|---|
| **Native X-Plane 12 navdata** | `earth_fix.dat`, `earth_nav.dat`, `earth_awy.dat` (+ `earth_hold.dat`, `earth_mora.dat`) and `CIFP/*.dat` | `<XP12>/Custom Data/` (files at the root, no wrapper folder) |
| **SSG 747-8 / E-Jets Evolution (UFMC)** | `ufmc_sid.dat`, `ufmc_star.dat` (+ `ufmc_approaches.dat`, `earth_awy.dat`), tagged `SSG` / `UFMC` / `747-8` / `748` | `<XP12>/Custom Data/UFMC/` |
| **GNS430 / legacy navdata** | `Airports.txt`, `Navaids.txt`, `Waypoints.txt` and `Proc/` — with or without a `navdata/` parent folder | `<XP12>/Custom Data/GNS430/navdata/` |
| **FlightFactor STSFF** (B757, B767, B777v1, A350 STSFF) | Same schema, tagged `STSFF` / `FlightFactor` / `FF757` / `FF767` / `FF777` / `757` / `767` / `777` / `A350` | `<XP12>/Custom Data/STSFF/navdata/` |
| **Felis 747-200 Classic** | GNS430 schema, tagged `Felis` / `747-200` / `742` / `B742` | `<XP12>/Aircraft/<detected Felis folder>/Custom Data/GNS430/navdata/` (or the core GNS430 target) |
| **FlightFactor A320 Ultimate** | `nav1.db`, `nav2.db` (+ `cycle_info.txt`) | `<XP12>/Aircraft/<detected A320 folder>/data/` |
| **IXEG 737 Classic** | `wpNavAPT.txt`, `wpNavAID.txt`, `wpNavFIX.txt`, `wpNavRTE.txt`, `SidStar/` | `<XP12>/Aircraft/<detected IXEG folder>/fmc_data/` |
| **Rotate MD-80 / MD-11** | `airports.txt`, `navaids.txt`, `waypoints.txt`, `ats.txt`, `procedures/` | `<XP12>/Aircraft/<detected Rotate folder>/NavData/` or `Custom Data/Rotate/` (toolbar option) |

Add-ons that read the native navdata need **no separate install**:
ToLiss A319/A320/A321, Zibo Mod 737-800, X-Crafts E-Jets, HotStart CL650,
FlightFactor 777v2 Ultimate, FlyJSim Q4XP, iniBuilds A300-600R / Beluga, and
Aerobask / TorqueSim / Thranda aircraft. The app shows the add-ons it found in its header.

Sub-archives inside a mega-pack are opened recursively, so a nested `airac_2602.zip`
is classified like a normal zip. A folder of zips can be added in one click.

### Signature rules, not file names

A package called `navdata_2501.zip` is not trusted. The scanner:

1. Finds candidate dataset roots from marker files (for example `earth_fix.dat`).
2. Checks the required file schema and minimum counts (for example at least one `CIFP/*.dat`).
3. Scores competing rules with path tags (`STSFF`, `GNS430`, `IXEG`, `MD-80`, …).
   A generic GNS430 package without aircraft tags goes to GNS430.
4. Shows the result and lets you change the target from a dropdown when several rules fit.
   A GNS430 package can be switched to STSFF there.

Both GNS430 and STSFF work with either layout: files at the archive root
(`Airports.txt`, `Proc/`, …) or wrapped in `navdata/`. The installer removes the
wrapper, so `Airports.txt` and `Proc/` always land directly in the `.../navdata/` folder.

If no rule matches, nothing is installed and the log says why.

---

## 3. Use

1. Start the app: `python XP12-AIRAC-Manager.py` (or run `XP12-AIRAC-Manager.exe`).
2. Select the X-Plane 12 folder. The app auto-detects common install locations on first start.
   The folder must contain `X-Plane.exe` (`X-Plane`, `X-Plane-x86_64` or `X-Plane.app`).
   A missing `Custom Data/` folder is created at install time.
3. Add the AIRAC `.zip` with **Add .zip**, **Add folder**, or drag and drop (if `tkinterdnd2` is installed).
4. Check the list:
   * **CORE SIMULATOR**: native, GNS430, STSFF
   * **DETECTED AIRCRAFT ADD-ONS**: aircraft rules, found in `<XP12>/Aircraft/`
   * each row shows `INSTALLED AIRAC xxxx → TARGET AIRAC yyyy`, the signature and the destination
   * aircraft that are not installed are greyed out and marked **Not installed**; tick them
     to use the default folder, or use **Locate…** to pick the aircraft folder
5. Press **Install selected**. Progress and every path are written to the log.

### Safety

* **Stage → verify → backup → clean → write.** Files are extracted and checked in a temp
  folder first. If anything is missing, the destination is not touched.
* **Backup before replace:** `Custom Data_backup_2501_20261211_153000` next to the folder.
  A second install in the same second gets `_2`, `_3`, …
* **Scoped backup:** only the files of the target are copied — the rule's `backup_globs`
  (for native: `earth_*.dat`, `CIFP`, `cycle_info.txt`, `user_*.dat`) plus every file
  that will be overwritten. The rest of `Custom Data/` is never copied.
* **Backup pruning:** the toolbar control **Keep backups** (1, 2, 3, 5 or All, default 2)
  limits the backups for each target. After a good install, older
  `<dest>_backup_<cycle>_<stamp>` folders are deleted and logged. The new backup is never deleted.
* **Referential integrity for native data:** old `earth_*.dat` and `CIFP/` are removed
  before the new set is written, so two cycles are never mixed. An old `cycle_info.txt`
  is removed too, and a new one is written when the package has none. Your own files
  (for example `user_nav.dat`) stay.
* Only the dataset folders are changed. No registry, no config and no sim settings are edited.
* Rollback: delete the new files and rename the backup folder back.

---

## 4. Add your own aircraft (extensible registry)

All rules live in `DEFAULT_REGISTRY` in `XP12-AIRAC-Manager.py`. You can also drop a
`targets.json` next to the `.py` or `.exe`. Rules with the same `id` override the built-in one.
`targets.example.json` is a ready template: copy it to `targets.json`, edit one rule, restart
the app. No rebuild is needed.

```json
[
  {
    "id": "example-aircraft",
    "name": "Example Aircraft FMS",
    "group": "aircraft",
    "root_markers": ["navdata/routes.dat"],
    "require": ["navdata/airports.dat", "navdata/waypoints.dat"],
    "require_counts": {"navdata/procedures/*": 1},
    "hints": {"example": 60, "fms": 30},
    "cycle_files": ["navdata/cycle_info.txt"],
    "destination": "Aircraft/{aircraft}/navdata",
    "detect": "(?i)example\\s*aircraft",
    "fallback_folder": "Example Aircraft",
    "clean": ["*"],
    "backup_globs": ["*"],
    "priority": 88,
    "note": "Custom rule"
  }
]
```

Fields:

* `root_markers` – path endings that locate the dataset root inside the archive.
* `require` / `require_counts` – globs (and minimum counts) relative to that root.
* `hints` – substrings that raise the score when two rules share a schema.
* `destination` – relative to the XP12 root; `{aircraft}` is the detected folder.
* `alt_destination` – used when the matching setting is on (`Rotate → Custom Data/Rotate`).
* `clean` – top-level globs removed before writing.
* `backup_globs` – globs copied into the backup before writing (default `["*"]`).
* `require_hint` – optional words that must appear in the archive path, for schemas that
  share a format with another target (for example `felis`, `747-200`).
* `ui_note` – optional sentence shown under the target in the checklist.
* `detect` – regex for the installed aircraft folder (the `.acf` name is checked too).
* `cycle_files` – files that contain the AIRAC cycle, in the package and at the destination.

---

## 5. Build the standalone app

### Windows

Double-click `build_exe.bat`. It does these steps:

1. Checks `python` and `tkinter`. It stops with a clear message when either is missing.
2. Installs PyInstaller when it is missing.
3. Tries to install `tkinterdnd2`. If that fails, the build continues without drag and drop.
4. Runs `python make_icon.py` when `app_icon.ico` is missing, then adds
   `--icon=app_icon.ico` when the file exists.
5. Runs:

```
python -m PyInstaller --noconfirm --onefile --windowed --clean \
  --name "XP12-AIRAC-Manager" --collect-all tkinterdnd2 --icon=app_icon.ico XP12-AIRAC-Manager.py
```

6. Deletes `build\` and `*.spec`, and keeps `dist\XP12-AIRAC-Manager.exe` (about 18 MB).

Send the `.exe` alone. Each user selects their own X-Plane 12 folder.

### macOS

```
chmod +x build_app.sh
./build_app.sh
```

Result: `dist/XP12-AIRAC-Manager.app` (windowed bundle, without `--onefile`).
For a custom icon, put `app_icon.icns` next to the script. macOS needs `.icns`;
the generated `app_icon.ico` is for Windows only.

### Linux

```
chmod +x build_app.sh
./build_app.sh
```

Result: `dist/XP12-AIRAC-Manager` (one file, `--onefile --windowed`).
On Debian/Ubuntu, install tkinter first: `sudo apt install python3-tk`.

The shell script installs PyInstaller (with a `--user` fallback), adds `tkinterdnd2`
when it is available, and removes `build/` and the `.spec` file after a good build.

`make_icon.py` needs no packages. It writes a 16–256 px icon: cyan compass ring,
radar sweep and north needle on `#070f16`, the same colours as the app.

---

## 6. Command line check

```
python XP12-AIRAC-Manager.py --scan "C:\Downloads\airac_2501.zip"
python XP12-AIRAC-Manager.py --scan "C:\Downloads\AIRAC-packs"
```

It prints each dataset, the detected cycle, the signature and the destination, then exits.
Useful to check a package without installing it. The built app accepts the same flag:

```
XP12-AIRAC-Manager.exe --scan "C:\Downloads\airac_2501.zip"
```

---

## 7. Settings and files

| File | Purpose |
|---|---|
| `xp12_airac_settings.json` | Last X-Plane folder, Rotate destination and `keep_backups` count (created next to the app) |
| `targets.json` | Optional extra or overriding target rules |
| `<dest>_backup_<cycle>_<stamp>/` | Timestamped copy of the navdata files that are replaced |

---

## 8. Limits

* The classifier reads zip directories and small text headers only, so a 1 GB+ package
  scans quickly. Nested zips larger than 512 MB are skipped with a log warning.
* The installed cycle is read from `cycle_info.txt`, `cycle.txt`, `navdata/cycle_info.txt`
  or the `data cycle 2501` line in the first 5 lines of `earth_nav.dat` / `earth_fix.dat`.
  Calendar years such as 2026 are rejected as cycles. Databases with no text header
  (some `nav1.db` builds) show **No cycle info**; the install still works.
* Rotate MD-11 support uses the same schema as the MD-80. Check the destination dropdown
  if a package has no MD-80/MD-11 tag in its path.
* The Windows build is verified with PyInstaller 6.22 on Python 3.15: one `.exe` with the
  icon and drag-and-drop, and `--scan` works in that `.exe`. The macOS and Linux scripts
  were syntax-checked but not run.
* Tested with synthetic Navigraph-style fixtures that cover every rule, nested zips,
  wrapper folders, backup creation and a failed install. Not tested against a live
  Navigraph download or a running X-Plane 12 installation.
