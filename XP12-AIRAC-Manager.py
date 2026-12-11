#!/usr/bin/env python3
"""
X-Plane 12 AIRAC Manager - native Python desktop app.

One AIRAC .zip (or a folder of sub-archives) -> classify every dataset by its
file signature -> back up and install it into the correct X-Plane 12 path.

Design follows monkeysrules/MSFS24-Airac-updater:
  * single-file Python, tkinter UI (customtkinter optional, not required)
  * left library panel + hero stats + scrollable target checklist + log console
  * timestamped backup folder next to every destination
  * INSTALLED vs TARGET cycle tracking from cycle_info.txt

Run:     python XP12-AIRAC-Manager.py
Scan:    python XP12-AIRAC-Manager.py --scan path\\to\\airac.zip
Build:   build_exe.bat  (PyInstaller onefile, windowed)

No third-party packages are required. tkinterdnd2 is used only if installed.
"""
from __future__ import annotations

import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP_NAME = "X-Plane 12 AIRAC Manager"
VERSION = "1.0"
SETTINGS_FILE = "xp12_airac_settings.json"
REGISTRY_FILE = "targets.json"

# Optional drag and drop. The app is fully usable without it.
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    HAS_DND = True
except Exception:  # pragma: no cover - optional dependency
    HAS_DND = False

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
MONO = "Consolas" if IS_WIN else ("Menlo" if IS_MAC else "DejaVu Sans Mono")
UI_FONT = "Segoe UI" if IS_WIN else ("Helvetica Neue" if IS_MAC else "DejaVu Sans")

# --------------------------------------------------------------------------
# Theme
# --------------------------------------------------------------------------
BG = "#070f16"
BG2 = "#0b1822"
CARD = "#0f2130"
CARD_DIM = "#0c1a24"
CARD2 = "#14303f"
LINE = "#1d3d51"
ACCENT = "#22d3ee"
ACCENT_DEEP = "#0c3a46"
TEXT = "#e7f1f8"
MUTED = "#7f9aad"
OK = "#34d399"
WARN = "#fbbf24"
BAD = "#f87171"
INFO = "#93c5fd"

SKIP_DIRS = {"__macosx", ".ds_store", "thumbs.db", "desktop.ini", ".git"}
MAX_NESTED_BYTES = 512 * 1024 * 1024
MAX_NEST_DEPTH = 2

XP_BINARIES = ("X-Plane.exe", "x-plane.exe", "X-Plane", "X-Plane-x86_64", "X-Plane.app")

# --------------------------------------------------------------------------
# Target registry
#
# Every install target is data, not code. Add a new aircraft by copying a rule.
# Fields:
#   id             unique string
#   name           shown in the UI
#   group          "core" (simulator) or "aircraft" (add-on)
#   root_markers   path endings that locate the dataset root inside the archive
#   require        globs that must exist under that root
#   require_counts {"glob": minimum} further requirements
#   require_hint   words that must appear in the archive path before this rule applies
#   hints          {substring: score} used to pick between similar schemas
#   cycle_files    archive/destination files that carry the AIRAC cycle
#   destination    path relative to the XP12 root; {aircraft} = detected folder
#   alt_destination optional path used when a setting is enabled
#   clean          top-level globs removed before writing (referential safety)
#   backup_globs   globs copied into the backup before writing (default ["*"])
#   detect         regex matched against the installed aircraft folder
#   fallback_folder  default folder name for a manual override
#   priority       base score for classification
#   note           short explanation shown in the UI
# --------------------------------------------------------------------------
DEFAULT_REGISTRY = [
    {
        "id": "xp12-native",
        "name": "X-Plane 12 Native Navdata",
        "group": "core",
        "root_markers": ["earth_fix.dat"],
        "require": ["earth_fix.dat", "earth_nav.dat", "earth_awy.dat"],
        "require_counts": {"CIFP/*.dat": 1},
        "optional": ["earth_hold.dat", "earth_mora.dat", "cycle_info.txt"],
        "hints": {"xplane12": 40, "x-plane 12": 40, "xp12": 25, "custom data": 20, "navigraph": 10},
        "cycle_files": ["cycle_info.txt"],
        "destination": "Custom Data",
        "clean": ["earth_*.dat", "CIFP", "cycle_info.txt"],
        "backup_globs": ["earth_*.dat", "CIFP", "cycle_info.txt", "user_*.dat"],
        "priority": 100,
        "note": "Placed directly in Custom Data/ (no wrapper folder).",
    },
    {
        "id": "ssg-ufmc",
        "name": "SSG Boeing 747-8 / E-Jets (UFMC)",
        "group": "core",
        "root_markers": ["ufmc_sid.dat", "pssstar.dat"],
        "require": ["ufmc_sid.dat", "ufmc_star.dat"],
        "optional": ["ufmc_approaches.dat", "earth_awy.dat", "cycle_info.txt"],
        "hints": {"ssg": 80, "ufmc": 80, "747-8": 50, "748": 40},
        "cycle_files": ["cycle_info.txt"],
        "destination": "Custom Data/UFMC",
        "clean": ["*"],
        "backup_globs": ["*"],
        "priority": 88,
        "note": "SSG 747-8 and E-Jets Evolution read Custom Data/UFMC.",
    },
    {
        "id": "gns430",
        "name": "X-Plane GNS430 / Legacy Navdata",
        "group": "core",
        "root_markers": ["Airports.txt"],
        "require": ["Airports.txt", "Navaids.txt", "Waypoints.txt"],
        "require_counts": {"Proc/*": 1},
        "optional": ["ATS.txt", "cycle_info.txt"],
        "hints": {"gns430": 60, "gns 430": 60, "xplane_gns430": 70, "reality xp": 25},
        "cycle_files": ["cycle_info.txt", "navdata/cycle_info.txt"],
        "destination": "Custom Data/GNS430/navdata",
        "clean": ["*"],
        "backup_globs": ["*"],
        "priority": 85,
        "note": "Default for legacy GNS430 navdata. Reclassify to STSFF in the dropdown.",
    },
    {
        "id": "stsff",
        "name": "FlightFactor STSFF Navdata (B757 / B767 / B777 / A350)",
        "group": "core",
        "root_markers": ["Airports.txt"],
        "require": ["Airports.txt", "Navaids.txt", "Waypoints.txt"],
        "require_counts": {"Proc/*": 1},
        "optional": ["ATS.txt", "cycle_info.txt"],
        "hints": {"stsff": 80, "flightfactor": 60, "ff757": 50, "ff767": 50, "ff777": 50,
                  "boeing 757": 40, "boeing 767": 40, "boeing 777": 40,
                  "757": 30, "767": 30, "777": 30, "a350": 45},
        "cycle_files": ["cycle_info.txt", "navdata/cycle_info.txt"],
        "destination": "Custom Data/STSFF/navdata",
        "clean": ["*"],
        "backup_globs": ["*"],
        "priority": 70,
        "note": "Shared by the FlightFactor 757, 767, 777v1 and A350 STSFF.",
    },
    {
        "id": "felis-742",
        "name": "Felis Boeing 747-200 Classic",
        "group": "aircraft",
        "root_markers": ["Airports.txt"],
        "require": ["Airports.txt", "Navaids.txt", "Waypoints.txt"],
        "require_counts": {"Proc/*": 1},
        "optional": ["ATS.txt", "cycle_info.txt"],
        "require_hint": ["felis", "747-200", "742", "b742"],
        "hints": {"felis": 90, "747-200": 70, "742": 60, "b742": 60},
        "cycle_files": ["cycle_info.txt", "navdata/cycle_info.txt"],
        "destination": "Aircraft/{aircraft}/Custom Data/GNS430/navdata",
        "detect": r"(?i)felis|747-200|b742",
        "fallback_folder": "Felis 747-200",
        "clean": ["*"],
        "backup_globs": ["*"],
        "priority": 90,
        "note": "Felis 747-200 GNS430 navdata.",
        "ui_note": "Felis also reads Custom Data/GNS430: install the core GNS430 target "
                   "when no aircraft-local folder is found.",
    },
    {
        "id": "ffa320",
        "name": "FlightFactor A320 Ultimate",
        "group": "aircraft",
        "root_markers": ["nav1.db"],
        "require": ["nav1.db", "nav2.db"],
        "optional": ["cycle_info.txt"],
        "hints": {"a320": 40, "ultimate": 30, "ffa320": 60},
        "cycle_files": ["cycle_info.txt"],
        "destination": "Aircraft/{aircraft}/data",
        "detect": r"(?i)a320.*(ultim|ff)|ffa320|ultimate.*a320",
        "fallback_folder": "FlightFactor A320 Ultimate",
        "clean": [],
        "backup_globs": ["*"],
        "priority": 95,
        "note": "Aircraft-specific databases, backed up before the swap.",
    },
    {
        "id": "ixeg737",
        "name": "IXEG 737 Classic",
        "group": "aircraft",
        "root_markers": ["wpNavAPT.txt"],
        "require": ["wpNavAID.txt", "wpNavFIX.txt", "wpNavRTE.txt"],
        "require_counts": {"SidStar/*": 1},
        "hints": {"ixeg": 80, "737 classic": 40, "fmc_data": 50, "wpnav": 30},
        "cycle_files": ["cycle_info.txt"],
        "destination": "Aircraft/{aircraft}/fmc_data",
        "detect": r"(?i)ixeg|737\s*classic",
        "fallback_folder": "IXEG 737 Classic",
        "clean": ["SidStar", "cycle_info.txt"],
        "backup_globs": ["*"],
        "priority": 92,
        "note": "fmc_data is replaced, SidStar procedures included.",
    },
    {
        "id": "rotate-md80",
        "name": "Rotate MD-80",
        "group": "aircraft",
        "root_markers": ["airports.txt"],
        "require": ["navaids.txt", "waypoints.txt", "ats.txt"],
        "require_counts": {"procedures/*": 1},
        "hints": {"rotate": 40, "md-80": 70, "md80": 70},
        "cycle_files": ["cycle_info.txt"],
        "destination": "Aircraft/{aircraft}/NavData",
        "alt_destination": "Custom Data/Rotate",
        "detect": r"(?i)rotate.*md.?80|md.?80.*rotate",
        "fallback_folder": "Rotate-MD-80",
        "clean": ["procedures", "cycle_info.txt"],
        "backup_globs": ["*"],
        "priority": 90,
        "note": "Can also go to Custom Data/Rotate (option in the toolbar).",
    },
    {
        "id": "rotate-md11",
        "name": "Rotate MD-11",
        "group": "aircraft",
        "root_markers": ["airports.txt"],
        "require": ["navaids.txt", "waypoints.txt", "ats.txt"],
        "require_counts": {"procedures/*": 1},
        "hints": {"rotate": 40, "md-11": 70, "md11": 70},
        "cycle_files": ["cycle_info.txt"],
        "destination": "Aircraft/{aircraft}/NavData",
        "alt_destination": "Custom Data/Rotate",
        "detect": r"(?i)rotate.*md.?11|md.?11.*rotate",
        "fallback_folder": "Rotate-MD-11",
        "clean": ["procedures", "cycle_info.txt"],
        "backup_globs": ["*"],
        "priority": 89,
        "note": "Can also go to Custom Data/Rotate (option in the toolbar).",
    },
]

# These add-ons read the native Custom Data navdata. They need no separate install.
NATIVE_COMPAT = [
    {"name": "ToLiss A319 / A320 / A321", "detect": r"(?i)toliss"},
    {"name": "Zibo Mod 737-800", "detect": r"(?i)zibo|737-800x"},
    {"name": "X-Crafts E-Jets", "detect": r"(?i)x-?crafts?"},
    {"name": "HotStart CL650", "detect": r"(?i)cl650|challenger\s*650"},
    {"name": "FlightFactor 777v2 Ultimate",
     "detect": r"(?i)777.*v2|777-200er.*v2|flightfactor.*777"},
    {"name": "FlyJSim Q4XP", "detect": r"(?i)q4xp|dash\s*8.*q400"},
    {"name": "iniBuilds A300-600 / Beluga", "detect": r"(?i)inibuilds|a300"},
    {"name": "Aerobask / TorqueSim / Thranda", "detect": r"(?i)aerobask|torquesim|thranda"},
]

STATUS_META = {
    "current": ("Up to date", OK),
    "update": ("Update", WARN),
    "new": ("New install", ACCENT),
    "unknown": ("No cycle info", MUTED),
    "not_installed": ("Not installed", BAD),
}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def app_dir() -> Path:
    """Folder of the .py or of the packaged .exe."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


def fmt_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    return f"{n / 1024 / 1024 / 1024:.2f} GB"


def read_head(path: Path, limit: int = 4096) -> str:
    try:
        if path.stat().st_size > 4 * 1024 * 1024:
            return ""
        with open(path, "rb") as fh:
            raw = fh.read(limit)
        return raw.decode("utf-8", "replace")
    except OSError:
        return ""


def valid_yy(prefix: str, month: str) -> bool:
    try:
        return 20 <= int(prefix) <= 35 and 1 <= int(month) <= 13
    except ValueError:
        return False


def looks_like_year(token: str) -> bool:
    """2020..2035 are calendar years, not AIRAC cycles."""
    return token[:2] == "20" and 20 <= int(token[2:]) <= 35


def parse_cycle(text: str, allow_loose: bool = True) -> str:
    """Find an AIRAC cycle such as 2501 in a header or a file name.

    A bare 4-digit number is only accepted when it is a valid cycle. Calendar
    years (2020..2035) are rejected unless an AIRAC/CYCLE label is present.
    """
    if not text:
        return ""
    m = re.search(r"airac\s*(?:cycle)?\s*[:#_-]?\s*(\d{4})", text, re.I)
    if m and valid_yy(m.group(1)[:2], m.group(1)[2:]):
        return m.group(1)
    m = re.search(r"cycle\s*[:#_-]?\s*(\d{4})", text, re.I)
    if m and valid_yy(m.group(1)[:2], m.group(1)[2:]):
        return m.group(1)
    m = re.search(r"data\s+cycle\s*[:#_-]?\s*(\d{4})", text, re.I)
    if m and valid_yy(m.group(1)[:2], m.group(1)[2:]):
        return m.group(1)
    if not allow_loose:
        return ""
    for m in re.finditer(r"(?<!\d)(\d{4})(?:v\d+)?(?!\d)", text):
        token = m.group(1)
        if not valid_yy(token[:2], token[2:]):
            continue
        if looks_like_year(token):
            continue
        return token
    return ""


def parse_cycle_info(text: str) -> str:
    return parse_cycle(text, allow_loose=False)


def parse_navdata_header(text: str) -> str:
    """Read 'data cycle 2501' from the first 5 lines of earth_nav.dat / earth_fix.dat."""
    for line in text.splitlines()[:5]:
        m = re.search(r"data\s+cycle\s*[:#_-]?\s*(\d{4})", line, re.I)
        if m and valid_yy(m.group(1)[:2], m.group(1)[2:]):
            return m.group(1)
    return ""


def cycle_label(cycle: str) -> str:
    return f"AIRAC {cycle}" if cycle else "AIRAC ----"


def short_path(value: str, limit: int = 74) -> str:
    if len(value) <= limit:
        return value
    return "…" + value[-(limit - 1):]


def norm_join(*parts: str) -> str:
    return "/".join(p.strip("/") for p in parts if p and p.strip("/"))


def any_glob(rel_paths, pattern: str) -> bool:
    p = pattern.lower().rstrip("/")
    for rel in rel_paths:
        low = rel.lower()
        if fnmatch(low, p) or fnmatch(low, p + "/*"):
            return True
        if "/" not in p and fnmatch(low.rsplit("/", 1)[-1], p):
            return True
        if p.startswith("**/") and fnmatch(low, p[3:]):
            return True
    return False


def count_glob(rel_paths, pattern: str) -> int:
    p = pattern.lower().rstrip("/")
    total = 0
    for rel in rel_paths:
        low = rel.lower()
        if fnmatch(low, p) or fnmatch(low, p + "/*"):
            total += 1
        elif "/" not in p and fnmatch(low.rsplit("/", 1)[-1], p):
            total += 1
    return total


# --------------------------------------------------------------------------
# Settings and registry
# --------------------------------------------------------------------------
def load_settings() -> dict:
    path = app_dir() / SETTINGS_FILE
    defaults = {"xp12_root": "", "rotate_custom_data": False, "keep_backups": 2}
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update({k: data[k] for k in defaults if k in data})
    except (OSError, ValueError):
        pass
    try:
        defaults["keep_backups"] = max(0, int(defaults["keep_backups"]))
    except (TypeError, ValueError):
        defaults["keep_backups"] = 2
    return defaults


def save_settings(settings: dict) -> None:
    try:
        (app_dir() / SETTINGS_FILE).write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except OSError:
        pass


def load_registry() -> list:
    """Built-in rules plus any extra or overriding rules from targets.json."""
    rules = [dict(r) for r in DEFAULT_REGISTRY]
    path = app_dir() / REGISTRY_FILE
    if not path.is_file():
        return rules
    try:
        extra = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return rules
    if not isinstance(extra, list):
        return rules
    by_id = {r["id"]: r for r in rules}
    for raw in extra:
        if not isinstance(raw, dict) or not raw.get("id") or not raw.get("name"):
            continue
        if not raw.get("root_markers") or not raw.get("destination"):
            continue
        merged = {
            "group": "aircraft",
            "require": [],
            "require_counts": {},
            "hints": {},
            "cycle_files": ["cycle_info.txt"],
            "clean": [],
            "backup_globs": ["*"],
            "priority": 60,
            "note": "Custom rule from targets.json",
        }
        merged.update(raw)
        if merged["id"] in by_id:
            rules[rules.index(by_id[merged["id"]])] = merged
        else:
            rules.append(merged)
        by_id[merged["id"]] = merged
    return rules


def xplane_candidates() -> list:
    home = Path.home()
    out = [
        home / "X-Plane 12",
        Path("/Applications/X-Plane 12"),
        Path("C:/X-Plane 12"),
        Path("D:/X-Plane 12"),
        Path("E:/X-Plane 12"),
        Path("F:/X-Plane 12"),
        Path("C:/Program Files/X-Plane 12"),
        Path("C:/Program Files (x86)/Steam/steamapps/common/X-Plane 12"),
        Path("D:/Steam/steamapps/common/X-Plane 12"),
        Path("E:/SteamLibrary/steamapps/common/X-Plane 12"),
        Path("D:/SteamLibrary/steamapps/common/X-Plane 12"),
    ]
    if IS_WIN:
        for drive in "CDEFGH":
            out.append(Path(f"{drive}:/X-Plane 12"))
            out.append(Path(f"{drive}:/Games/X-Plane 12"))
    return out


def validate_xp_root(root: Path) -> tuple:
    """Return (ok, messages). ok means the folder is an X-Plane install."""
    messages = []
    if not root or not root.is_dir():
        return False, ["Folder does not exist."]
    binary = next((b for b in XP_BINARIES if (root / b).exists()), "")
    if binary:
        messages.append(f"{binary} found")
    else:
        messages.append("No X-Plane executable found")
    custom = None
    for name in ("Custom Data", "custom data", "CUSTOM DATA"):
        if (root / name).is_dir():
            custom = root / name
            break
    if custom:
        messages.append("Custom Data/ found")
    else:
        messages.append("Custom Data/ missing (will be created)")
    ok = bool(binary) and root.is_dir()
    return ok, messages


# --------------------------------------------------------------------------
# Archive layer: zip files, plus zips nested inside a mega-pack
# --------------------------------------------------------------------------
class ArchiveError(Exception):
    pass


class Archive:
    """A zip on disk. Nested .zip files are opened as child archives."""

    def __init__(self, path=None, data=None, label="", depth=0, prefix="", notes=None):
        if path is None and data is None:
            raise ArchiveError("no archive source")
        self.path = Path(path) if path is not None else None
        self.depth = depth
        self.prefix = prefix
        self.notes = notes if notes is not None else []
        self.label = label or (self.path.name if self.path else "nested.zip")
        source = str(self.path) if self.path is not None else io.BytesIO(data)
        try:
            self.zf = zipfile.ZipFile(source)
        except (zipfile.BadZipFile, OSError) as exc:
            raise ArchiveError(f"{self.label}: not a readable zip ({exc})") from exc
        self.children = {}
        if depth < MAX_NEST_DEPTH:
            for info in self.zf.infolist():
                if info.is_dir() or not info.filename.lower().endswith(".zip"):
                    continue
                if info.file_size > MAX_NESTED_BYTES:
                    self.notes.append(f"Skipped large nested zip {info.filename}")
                    continue
                try:
                    self.children[self.prefix + info.filename + "!/"] = Archive(
                        data=self.zf.read(info),
                        label=f"{self.label}/{Path(info.filename).name}",
                        depth=depth + 1,
                        prefix=self.prefix + info.filename + "!/",
                        notes=self.notes,
                    )
                except (ArchiveError, zipfile.BadZipFile, OSError):
                    self.notes.append(f"Skipped broken nested zip {info.filename}")

    def iter_files(self):
        for info in self.zf.infolist():
            if info.is_dir():
                continue
            yield self.prefix + info.filename, info.file_size
        for child in self.children.values():
            yield from child.iter_files()

    def read(self, vpath: str) -> bytes:
        for prefix, child in self.children.items():
            if vpath.startswith(prefix):
                return child.read(vpath)
        if not vpath.startswith(self.prefix):
            raise ArchiveError(f"path not in this archive: {vpath}")
        return self.zf.read(vpath[len(self.prefix):])

    def close(self) -> None:
        for child in self.children.values():
            child.close()
        try:
            self.zf.close()
        except OSError:
            pass


@dataclass
class FileRef:
    vpath: str
    rel: str
    size: int


@dataclass
class Dataset:
    key: str
    rule: dict
    options: list
    archive: Archive
    archive_label: str
    archive_path: object
    root: str
    files: list
    reasons: list
    target_cycle: str
    cycle_source: str
    selected: bool = True
    aircraft_folder: object = None
    dest_rel: str = ""
    dest: object = None
    requires_aircraft: bool = False
    installed_cycle: str = ""
    installed_source: str = ""
    status: str = "new"
    duplicate: bool = False
    score: int = 0
    last_backup: str = ""

    @property
    def rule_id(self) -> str:
        return self.rule["id"]

    @property
    def source_root(self) -> str:
        return self.root or "(archive root)"

    @property
    def target_label(self) -> str:
        return cycle_label(self.target_cycle)


# --------------------------------------------------------------------------
# Classification
# --------------------------------------------------------------------------
def signature_reason(rule: dict, rels: list) -> str:
    wanted = [p for p in rule.get("require", []) if any_glob(rels, p)]
    extra = [f"{p} x{count_glob(rels, p)}" for p in (rule.get("require_counts") or {})]
    names = ", ".join(sorted({Path(w).name for w in wanted}))
    if extra:
        names = f"{names}, {', '.join(extra)}" if names else ", ".join(extra)
    return f"Signature: {names}" if names else "Signature: pattern match"


def find_roots(files: list, rule: dict) -> dict:
    """Locate dataset roots by matching marker paths (case-insensitive)."""
    roots = {}
    for marker in rule.get("root_markers", []):
        low_marker = marker.lower()
        for vpath, _size in files:
            low = vpath.lower()
            if not low.endswith(low_marker):
                continue
            root = vpath[: len(vpath) - len(marker)].rstrip("/")
            roots.setdefault(root, 0)
            roots[root] += 1
    return roots


def files_under(files: list, root: str) -> list:
    prefix = (root + "/") if root else ""
    out = []
    for vpath, size in files:
        if prefix:
            if not vpath.lower().startswith(prefix.lower()):
                continue
            rel = vpath[len(prefix):]
        else:
            rel = vpath
        if rel:
            out.append(FileRef(vpath=vpath, rel=rel, size=size))
    return out


def rule_matches(rule: dict, rels: list) -> bool:
    for pattern in rule.get("require", []):
        if not any_glob(rels, pattern):
            return False
    for pattern, minimum in (rule.get("require_counts") or {}).items():
        if count_glob(rels, pattern) < int(minimum):
            return False
    for pattern in rule.get("exclude", []):
        if any_glob(rels, pattern):
            return False
    return True


def context_text(archive: Archive, root: str, rels: list) -> str:
    sample = " ".join(r for r in rels[:80] if r)
    return f"{archive.label} {archive.path or ''} {root} {sample}".lower()[:6000]


def hint_ok(rule: dict, ctx: str) -> bool:
    """A rule with require_hint is used only when one of its words is in the path."""
    words = rule.get("require_hint") or []
    return not words or any(word.lower() in ctx for word in words)


def scan_archive(archive: Archive, registry: list, log=None) -> list:
    """Return one Dataset per classified dataset root in the archive."""
    files = list(archive.iter_files())
    if log:
        for note in archive.notes:
            log("warn", note)

    roots = {}
    for rule in registry:
        for root in find_roots(files, rule):
            rels = [f.rel for f in files_under(files, root)]
            if not rels or not rule_matches(rule, rels):
                continue
            ctx = context_text(archive, root, rels)
            if not hint_ok(rule, ctx):
                continue
            score = int(rule.get("priority", 50))
            hits_found = []
            for hint, weight in (rule.get("hints") or {}).items():
                if hint.lower() in ctx:
                    score += int(weight)
                    hits_found.append(hint)
            entry = roots.setdefault(root, {"rule": rule, "score": score,
                                            "hints": hits_found, "rels": rels})
            if score > entry["score"]:
                entry.update({"rule": rule, "score": score, "hints": hits_found})

    datasets = []
    for root, best in sorted(roots.items()):
        subset = files_under(files, root)
        rule = best["rule"]
        # Which other rules also accept this data? The user can switch manually.
        option_ctx = context_text(archive, root, [f.rel for f in subset])
        options = [r for r in registry
                   if rule_matches(r, [f.rel for f in subset]) and hint_ok(r, option_ctx)]
        if rule not in options:
            options.insert(0, rule)
        cycle, source = dataset_cycle(archive, rule, subset)
        reason = signature_reason(rule, best["rels"])
        if best["hints"]:
            reason += " · tag: " + ", ".join(sorted(set(best["hints"]))[:3])
        datasets.append(
            Dataset(
                key=f"{archive.label}:{root}:{rule['id']}",
                rule=rule,
                options=options,
                archive=archive,
                archive_label=archive.label,
                archive_path=archive.path,
                root=root,
                files=subset,
                reasons=[reason],
                target_cycle=cycle,
                cycle_source=source,
                score=best["score"],
            )
        )
    return datasets


def dataset_cycle(archive: Archive, rule: dict, subset: list) -> tuple:
    """Read the packaged cycle_info.txt, then fall back to file names."""
    patterns = list(rule.get("cycle_files") or []) + ["cycle_info.txt", "navdata/cycle_info.txt"]
    for pattern in patterns:
        for ref in subset:
            if any_glob([ref.rel], pattern):
                try:
                    text = archive.read(ref.vpath)[:4096].decode("utf-8", "replace")
                except (ArchiveError, zipfile.BadZipFile, OSError):
                    continue
                cycle = parse_cycle_info(text) or parse_cycle(text)
                if cycle:
                    return cycle, ref.rel
    for name in (archive.label, ref_label(archive), *[Path(f.rel).name for f in subset[:40]]):
        cycle = parse_cycle(name)
        if cycle:
            return cycle, f"name: {name}"
    return "", "not found"


def ref_label(archive: Archive) -> str:
    return str(archive.path.name) if archive.path else archive.label


# --------------------------------------------------------------------------
# X-Plane side: aircraft detection, destinations, installed cycles
# --------------------------------------------------------------------------
def scan_aircraft(xp_root) -> list:
    base = Path(xp_root) / "Aircraft"
    found = []
    if not base.is_dir():
        return found
    for dirpath, dirnames, filenames in os.walk(base):
        rel = os.path.relpath(dirpath, base)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if depth >= 4:
            dirnames[:] = []
        acfs = [f for f in filenames if f.lower().endswith(".acf")]
        if acfs:
            rel_posix = "" if rel == "." else Path(rel).as_posix()
            found.append({"rel": rel_posix, "name": Path(dirpath).name, "acf": acfs[0]})
            dirnames[:] = []
    return found


def find_aircraft(rule: dict, aircraft: list):
    pattern = rule.get("detect")
    if not pattern:
        return None
    try:
        rx = re.compile(pattern)
    except re.error:
        return None
    hits = [a for a in aircraft if rx.search(a["rel"]) or rx.search(a["acf"])]
    if not hits:
        return None
    hits.sort(key=lambda a: (len(Path(a["rel"]).parts), a["rel"]))
    return hits[0]["rel"]


def detect_native_compat(aircraft: list) -> list:
    out = []
    for entry in NATIVE_COMPAT:
        try:
            rx = re.compile(entry["detect"])
        except re.error:
            continue
        hits = [a["rel"] for a in aircraft if rx.search(a["rel"]) or rx.search(a["acf"])]
        out.append((entry["name"], hits))
    return out


def destination_for(rule: dict, aircraft_folder, settings: dict) -> str:
    template = rule.get("destination", "")
    if "{aircraft}" not in template:
        return template
    if rule["id"].startswith("rotate") and settings.get("rotate_custom_data"):
        return rule.get("alt_destination") or template
    folder = aircraft_folder or rule.get("fallback_folder") or "Unknown Aircraft"
    return template.replace("{aircraft}", str(folder))


def detect_installed_cycle(dest, rule: dict) -> tuple:
    """Read the installed AIRAC cycle from the destination folder."""
    dest = Path(dest)
    if not dest.is_dir():
        return "", ""
    patterns = list(rule.get("cycle_files") or []) + ["cycle_info.txt", "cycle.txt", "navdata/cycle_info.txt"]
    seen = set()
    for pattern in patterns:
        if pattern in seen:
            continue
        seen.add(pattern)
        try:
            matches = sorted(dest.glob(pattern))
        except (OSError, ValueError):
            continue
        for path in matches:
            if not path.is_file():
                continue
            cycle = parse_cycle_info(read_head(path, 8192))
            if cycle:
                return cycle, path.name
    for name in ("earth_nav.dat", "earth_fix.dat"):
        try:
            path = dest / name
            if path.is_file():
                cycle = parse_navdata_header(read_head(path, 2048))
                if cycle:
                    return cycle, f"{name} header"
        except OSError:
            continue
    return "", ""


def resolve_dataset(ds: Dataset, xp_root, aircraft: list, settings: dict) -> None:
    rule = ds.rule
    folder = None
    if rule.get("group") == "aircraft":
        folder = ds.aircraft_folder or find_aircraft(rule, aircraft)
    ds.aircraft_folder = folder
    ds.dest_rel = destination_for(rule, folder, settings)
    ds.requires_aircraft = "{aircraft}" in rule.get("destination", "") and not (
        rule["id"].startswith("rotate") and settings.get("rotate_custom_data")
    )
    ds.dest = (Path(xp_root) / ds.dest_rel) if xp_root else Path(ds.dest_rel)
    ds.installed_cycle, ds.installed_source = detect_installed_cycle(ds.dest, rule)
    if ds.requires_aircraft and not folder:
        ds.status = "not_installed"
        ds.selected = False
    elif not Path(ds.dest).is_dir() or not any(Path(ds.dest).iterdir()):
        ds.status = "new"
    elif ds.installed_cycle and ds.target_cycle and ds.installed_cycle == ds.target_cycle:
        ds.status = "current"
    elif ds.installed_cycle:
        ds.status = "update"
    else:
        ds.status = "unknown"


def reclassify(ds: Dataset, rule: dict, xp_root, aircraft: list, settings: dict) -> None:
    ds.rule = rule
    ds.reasons = [signature_reason(rule, [f.rel for f in ds.files])]
    resolve_dataset(ds, xp_root, aircraft, settings)


# --------------------------------------------------------------------------
# Installer
# --------------------------------------------------------------------------
def clean_rel_parts(rel: str) -> list:
    """Split an archive path. Reject absolute, parent-relative and junk entries."""
    raw = rel.replace("\\", "/")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        return []
    parts = []
    for part in raw.split("/"):
        if not part or part == ".":
            continue
        if part == ".." or part.lower() in SKIP_DIRS:
            return []
        parts.append(part)
    return parts


def strip_destination_wrapper(rel_parts: list, dest_name: str) -> list:
    """Remove duplicated wrapper folders such as 'Custom Data/Custom Data'."""
    targets = {dest_name.lower().replace("_", " "), "custom data", "gns430", "stsff"}
    parts = list(rel_parts)
    while len(parts) > 1:
        head = parts[0].lower().replace("_", " ")
        if head not in targets:
            break
        parts = parts[1:]
    return parts


def stage_dataset(ds: Dataset, stage: Path, log) -> list:
    rels = []
    for ref in ds.files:
        parts = clean_rel_parts(ref.rel)
        if not parts:
            continue
        parts = strip_destination_wrapper(parts, Path(ds.dest_rel).name)
        out = stage.joinpath(*parts)
        try:
            stage_root = stage.resolve()
            target = out.resolve()
            if not target.is_relative_to(stage_root):
                raise RuntimeError(f"unsafe path blocked: {ref.rel}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(ds.archive.read(ref.vpath))
            rels.append(Path(*parts).as_posix())
        except (ArchiveError, zipfile.BadZipFile, OSError, RuntimeError) as exc:
            raise RuntimeError(f"extract failed for {ref.rel}: {exc}") from exc
    return rels


def merge_tree(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            if target.exists() and not target.is_dir():
                target.unlink()
            merge_tree(item, target)
        else:
            if target.is_dir():
                shutil.rmtree(target)
            shutil.copy2(item, target)


def unique_path(path: Path) -> Path:
    """Never collide with an existing backup folder (same-second installs)."""
    if not path.exists():
        return path
    index = 2
    while True:
        candidate = path.with_name(f"{path.name}_{index}")
        if not candidate.exists():
            return candidate
        index += 1


def collect_backup_items(dest: Path, patterns: list, overwrite_rels: list) -> list:
    """Pick only the files that matter: backup_globs plus every overwritten file.

    Returns (source_path, relative_path) pairs with children of a picked folder removed.
    """
    dest = Path(dest)
    if not dest.is_dir():
        return []
    picked = {}
    for pattern in patterns or ["*"]:
        try:
            matches = list(dest.glob(pattern))
        except (OSError, ValueError):
            continue
        for item in matches:
            try:
                if not item.exists():
                    continue
                picked[item.relative_to(dest).as_posix()] = item
            except (OSError, ValueError):
                continue
    for rel in overwrite_rels:
        candidate = dest / Path(rel)
        try:
            if candidate.exists():
                picked[Path(rel).as_posix()] = candidate
        except OSError:
            continue
    items = []
    for rel in sorted(picked, key=lambda value: (value.count("/"), value)):
        nested = any(rel != other and rel.startswith(other + "/") for other in picked)
        if not nested:
            items.append((picked[rel], rel))
    return items


def prune_old_backups(dest: Path, keep: int, log, protect=None) -> int:
    """Delete the oldest <dest>_backup_<cycle>_<stamp> folders. keep=0 keeps all."""
    try:
        keep = int(keep)
    except (TypeError, ValueError):
        keep = 0
    if keep <= 0:
        return 0
    dest = Path(dest)
    parent = dest.parent
    if not parent.is_dir():
        return 0
    pattern = re.compile(rf"^{re.escape(dest.name)}_backup_\d{{4}}_\d{{8}}_\d{{6}}(?:_\d+)?$")
    backups = [p for p in parent.iterdir() if p.is_dir() and pattern.match(p.name)]
    if len(backups) <= keep:
        return 0

    def age(path):
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    backups.sort(key=lambda p: (age(p), p.name), reverse=True)
    protected = Path(protect).resolve() if protect else None
    pruned = 0
    for old in backups[keep:]:
        try:
            if protected and old.resolve() == protected:
                continue
        except OSError:
            continue
        shutil.rmtree(old, ignore_errors=True)
        if not old.exists():
            log("info", f"Pruned old backup: {old.name}")
            pruned += 1
    return pruned


def write_cycle_info(dest: Path, cycle: str, ds: Dataset) -> None:
    if not cycle or (dest / "cycle_info.txt").exists():
        return
    stamp = datetime.now().strftime("%d/%b/%Y %H:%M")
    body = (
        f"AIRAC cycle : {cycle}\n"
        f"Version     : 1\n"
        f"Generated by: {APP_NAME} {VERSION}\n"
        f"Source      : {ds.archive_label}\n"
        f"Installed   : {stamp}\n"
    )
    try:
        (dest / "cycle_info.txt").write_text(body, encoding="utf-8")
    except OSError:
        pass


def install_dataset(ds: Dataset, log, progress=None, keep_backups=None) -> bool:
    """Stage -> verify -> backup -> clean -> write. Nothing is touched on failure."""
    rule = ds.rule
    dest = Path(ds.dest)
    cycle = ds.target_cycle or "----"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    stage = Path(tempfile.mkdtemp(prefix="xp12airac-"))
    try:
        log("info", f"Installing {cycle_label(ds.target_cycle)} → {rule['name']}")
        if progress:
            progress(0.1, "Reading package")
        rels = stage_dataset(ds, stage, log)
        if not rels:
            log("error", "Archive produced no usable files — nothing changed.")
            return False

        missing = [p for p in rule.get("require", []) if not any_glob(rels, p)]
        for pattern, minimum in (rule.get("require_counts") or {}).items():
            if count_glob(rels, pattern) < int(minimum):
                missing.append(pattern)
        if missing:
            log("error", "Staged files are incomplete (" + ", ".join(missing) + ") — nothing changed.")
            return False
        if progress:
            progress(0.35, "Staged and verified")

        dest.parent.mkdir(parents=True, exist_ok=True)
        backup_items = collect_backup_items(
            dest, rule.get("backup_globs") or ["*"], [str(Path(r)) for r in rels]
        )
        backup = None
        if backup_items:
            backup = unique_path(dest.parent / f"{dest.name}_backup_{cycle}_{stamp}")
            try:
                backup.mkdir(parents=True, exist_ok=False)
                for source, rel in backup_items:
                    target = backup / rel
                    if source.is_dir():
                        shutil.copytree(source, target, symlinks=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, target)
                ds.last_backup = str(backup)
                names = ", ".join(rel for _src, rel in backup_items[:6])
                suffix = ", …" if len(backup_items) > 6 else ""
                log("success", f"Backup → {backup} ({len(backup_items)} item(s): {names}{suffix})")
            except OSError as exc:
                shutil.rmtree(backup, ignore_errors=True)
                log("error", f"Backup failed ({exc}) — install aborted, files untouched.")
                return False
        if progress:
            progress(0.55, "Backup done")

        for pattern in rule.get("clean") or []:
            if not any_glob(rels, pattern):
                # cycle_info.txt is regenerated, so an old one is stale even when
                # the package does not ship a new one. Keep it when the new cycle
                # is unknown, because then there is nothing to write in its place.
                if pattern != "cycle_info.txt" or not ds.target_cycle:
                    continue
            removed = 0
            for item in list(dest.glob(pattern)):
                try:
                    if item.is_dir():
                        shutil.rmtree(item)
                    else:
                        item.unlink()
                    removed += 1
                except OSError as exc:
                    log("warn", f"Could not remove {item}: {exc}")
            if removed:
                label = "old navdata files" if pattern == "*" else f"old {pattern}"
                log("info", f"Removed {label} ({removed} item{'s' if removed != 1 else ''})")
        if progress:
            progress(0.7, "Old data cleaned")

        merge_tree(stage, dest)
        write_cycle_info(dest, ds.target_cycle, ds)
        ds.installed_cycle, ds.installed_source = detect_installed_cycle(dest, rule)
        ds.status = "current" if ds.installed_cycle and ds.installed_cycle == ds.target_cycle else "unknown"
        if backup:
            keep = keep_backups if keep_backups is not None else load_settings().get("keep_backups", 2)
            prune_old_backups(dest, keep, log, protect=backup)
        if progress:
            progress(1.0, "Installed")
        log("success", f"{rule['name']}: {len(rels)} files → {dest}")
        if backup:
            log("info", f"Rollback: delete the new files and rename {backup.name} back to {dest.name}")
        return True
    except Exception as exc:  # keep the GUI alive, report clearly
        log("error", f"{rule['name']} failed: {exc}")
        return False
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# --------------------------------------------------------------------------
# CLI scan mode (also used for quick checks without the GUI)
# --------------------------------------------------------------------------
def expand_inputs(paths: list) -> list:
    zips = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            zips.extend(sorted(x for x in p.rglob("*.zip") if x.is_file()))
        elif p.is_file():
            zips.append(p)
    return zips


def cli_scan(paths: list) -> int:
    registry = load_registry()
    zips = expand_inputs(paths)
    if not zips:
        print("No .zip files found.")
        return 1
    total = 0
    for zpath in zips:
        try:
            archive = Archive(zpath)
        except ArchiveError as exc:
            print(f"ERROR {exc}")
            continue
        try:
            datasets = scan_archive(archive, registry, lambda lvl, msg: print(f"  {msg}"))
            print(f"\n{zpath.name}  ({fmt_bytes(zpath.stat().st_size)})")
            if not datasets:
                print("  no dataset recognised")
            for ds in datasets:
                total += 1
                dest = destination_for(ds.rule, None, {"rotate_custom_data": False})
                print(f"  [{ds.rule['id']}] {ds.rule['name']}")
                print(f"      target cycle : {cycle_label(ds.target_cycle)} ({ds.cycle_source})")
                print(f"      root         : {ds.source_root}")
                print(f"      files        : {len(ds.files)}")
                print(f"      destination  : {dest}")
                print(f"      {ds.reasons[0]}")
        finally:
            archive.close()
    print(f"\n{total} dataset(s) classified.")
    return 0


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------
class XP12AIRACManager:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = load_settings()
        self.registry = load_registry()
        self.xp_root = None
        self.archives = []
        self.datasets = []
        self.aircraft = []
        self.backups = []
        self.busy = False
        self.ui_queue = queue.Queue()

        self.root.title(f"{APP_NAME} {VERSION}")
        self.root.geometry("1460x900")
        self.root.minsize(1120, 720)
        self.root.configure(bg=BG)
        self._setup_style()
        self._build_ui()
        self._drain_queue()

        self.log("info", f"{APP_NAME} {VERSION} ready.")
        self.log("info", f"Rules loaded: {len(self.registry)} · drag & drop: {'on' if HAS_DND else 'off (browse instead)'}")
        saved = self.settings.get("xp12_root")
        if saved and Path(saved).is_dir():
            self.set_root(Path(saved), quiet=True)
        else:
            self.auto_detect_root()
        self.refresh_view()

    # ---------------- UI scaffolding ----------------
    def _setup_style(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Thin.Horizontal.TProgressbar", troughcolor=CARD2, background=ACCENT,
                        bordercolor=CARD2, lightcolor=ACCENT, darkcolor=ACCENT, thickness=8)
        style.configure("TCombobox", fieldbackground=CARD2, background=CARD2, foreground=TEXT)

    def _label(self, parent, text, size=9, weight="normal", fg=TEXT, bg=None, mono=False,
               wrap=0, justify="left", **kw):
        return tk.Label(parent, text=text, bg=bg or parent["bg"], fg=fg,
                        font=(MONO if mono else UI_FONT, size, weight),
                        wraplength=wrap, justify=justify, anchor="w", **kw)

    def _button(self, parent, text, command, primary=False, width=None, size=8):
        bg = ACCENT if primary else CARD2
        fg = "#04222a" if primary else TEXT
        btn = tk.Button(parent, text=text, command=command, bg=bg, fg=fg, bd=0, relief="flat",
                        activebackground=ACCENT if primary else LINE, activeforeground=fg,
                        font=(UI_FONT, size, "bold" if primary else "normal"),
                        padx=10, pady=5, cursor="hand2", highlightthickness=0)
        if width:
            btn.configure(width=width)
        return btn

    def _build_ui(self):
        header = tk.Frame(self.root, bg=BG2, height=68)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)

        badge = tk.Label(header, text=" XP12 ", bg=ACCENT, fg="#04222a",
                         font=(UI_FONT, 9, "bold"), padx=6, pady=6)
        badge.pack(side="left", padx=(16, 10), pady=16)
        title_box = tk.Frame(header, bg=BG2)
        title_box.pack(side="left", pady=12)
        self._label(title_box, "AIRAC MANAGER", size=12, weight="bold", bg=BG2).pack(anchor="w")
        self._label(title_box, "NAVDATA CONTROL · NATIVE APP", size=7, fg=MUTED, bg=BG2).pack(anchor="w")

        root_chip = tk.Frame(header, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        root_chip.pack(side="right", padx=16, pady=14)
        self._label(root_chip, "X-PLANE 12 ROOT", size=7, weight="bold", fg=MUTED, bg=CARD).pack(
            anchor="w", padx=10, pady=(6, 0))
        row = tk.Frame(root_chip, bg=CARD)
        row.pack(fill="x", padx=10, pady=(0, 6))
        self.root_var = tk.StringVar(value="not set")
        self._label(row, self.root_var.get(), size=8, mono=True, bg=CARD, width=52).pack(side="left")
        self.root_path_label = row.winfo_children()[-1]
        self.root_var.trace_add("write", lambda *a: self.root_path_label.configure(text=self.root_var.get()))
        self._button(row, "Open", self.open_custom_data, size=7).pack(side="left", padx=(6, 0))
        self._button(row, "Change", self.choose_root, size=7).pack(side="left", padx=4)

        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True)

        # -------- left column --------
        left = tk.Frame(main, bg=BG2, width=360, highlightbackground=LINE, highlightthickness=1)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)

        self._label(left, "SIMULATOR ROOT", size=7, weight="bold", fg=MUTED).pack(anchor="w", padx=14, pady=(14, 4))
        root_card = tk.Frame(left, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        root_card.pack(fill="x", padx=14)
        self.root_state = self._label(root_card, "No X-Plane 12 folder selected.", size=8,
                                      fg=MUTED, bg=CARD, wrap=300)
        self.root_state.pack(anchor="w", padx=10, pady=(8, 2))
        self.root_path = self._label(root_card, "—", size=7, mono=True, fg=MUTED, bg=CARD, wrap=300)
        self.root_path.pack(anchor="w", padx=10, pady=(0, 8))

        self._label(left, "AIRAC PACKAGES", size=7, weight="bold", fg=MUTED).pack(anchor="w", padx=14, pady=(16, 4))
        drop_bg = CARD
        self.drop = tk.Label(left, text="Drop AIRAC .zip here\nor click to browse\n\nFull-cycle zip, or a folder of zips",
                             bg=drop_bg, fg=TEXT, font=(UI_FONT, 9), justify="center",
                             relief="flat", bd=0, padx=16, pady=18, cursor="hand2",
                             highlightbackground=LINE, highlightthickness=1)
        self.drop.pack(fill="x", padx=14)
        self.drop.bind("<Button-1>", lambda e: self.browse_zips())
        if HAS_DND:
            try:
                self.drop.drop_target_register(DND_FILES)
                self.drop.dnd_bind("<<Drop>>", self._on_drop)
                self.root.drop_target_register(DND_FILES)
                self.root.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                pass

        btn_row = tk.Frame(left, bg=BG2)
        btn_row.pack(fill="x", padx=14, pady=6)
        self._button(btn_row, "Add .zip", self.browse_zips, primary=True).pack(side="left", expand=True, fill="x", padx=(0, 3))
        self._button(btn_row, "Add folder", self.browse_folder).pack(side="left", expand=True, fill="x", padx=3)
        self._button(btn_row, "Clear", self.clear_library).pack(side="left", expand=True, fill="x", padx=(3, 0))

        self._label(left, "LOADED ARCHIVES", size=7, weight="bold", fg=MUTED).pack(anchor="w", padx=14, pady=(12, 4))
        lib_wrap = tk.Frame(left, bg=BG2)
        lib_wrap.pack(fill="both", expand=True, padx=14)
        self.lib_list = tk.Listbox(lib_wrap, bg=CARD, fg=TEXT, selectbackground=ACCENT_DEEP,
                                   selectforeground=ACCENT, font=(MONO, 8), relief="flat",
                                   highlightthickness=1, highlightbackground=LINE,
                                   activestyle="none", height=8)
        self.lib_list.pack(side="left", fill="both", expand=True)
        scroll = tk.Scrollbar(lib_wrap, command=self.lib_list.yview, width=10)
        scroll.pack(side="right", fill="y")
        self.lib_list.configure(yscrollcommand=scroll.set)
        self.lib_list.bind("<Double-Button-1>", lambda e: self.rescan())

        self._label(left, "Files are classified by their contents, not by their names. "
                          "ToLiss, Zibo, X-Crafts, CL650, FF777v2, Q4XP, iniBuilds and Thranda "
                          "read the native Custom Data navdata, so one native install updates them too.",
                   size=7, fg=MUTED, wrap=320).pack(fill="x", padx=14, pady=12)

        # -------- right column --------
        right = tk.Frame(main, bg=BG)
        right.pack(side="right", fill="both", expand=True, padx=14, pady=12)

        hero = tk.Frame(right, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        hero.pack(fill="x")
        hero_top = tk.Frame(hero, bg=CARD)
        hero_top.pack(fill="x", padx=16, pady=(12, 0))
        self._label(hero_top, "X-Plane 12 navdata control", size=12, weight="bold", bg=CARD).pack(side="left")
        self.compat_label = self._label(hero_top, "", size=7, fg=MUTED, bg=CARD)
        self.compat_label.pack(side="right")
        self._label(hero, "One classified package, every target checked against its installed cycle. "
                          "Backups are made before anything is replaced.",
                   size=8, fg=MUTED, bg=CARD, wrap=900).pack(anchor="w", padx=16, pady=(0, 8))

        stats = tk.Frame(hero, bg=CARD)
        stats.pack(fill="x", padx=16)
        self.stat_labels = {}
        for key, text in (("target", "TARGET AIRAC"), ("installed", "INSTALLED NATIVE"),
                          ("ready", "READY"), ("backups", "BACKUPS")):
            box = tk.Frame(stats, bg=BG2, highlightbackground=LINE, highlightthickness=1)
            box.pack(side="left", padx=(0, 8), pady=2)
            self._label(box, text, size=6, weight="bold", fg=MUTED, bg=BG2).pack(anchor="w", padx=9, pady=(5, 0))
            value = self._label(box, "—", size=10, weight="bold", mono=True, bg=BG2)
            value.pack(anchor="w", padx=9, pady=(0, 5))
            self.stat_labels[key] = value

        actions = tk.Frame(hero, bg=CARD)
        actions.pack(fill="x", padx=16, pady=10)
        self.install_btn = self._button(actions, "Install selected (0)", self.do_install, primary=True, size=9)
        self.install_btn.configure(default="active")
        self.install_btn.pack(side="left", padx=(0, 6))
        self.install_btn.configure(padx=14, pady=7)
        self._button(actions, "Select core", lambda: self.select_scope("core")).pack(side="left", padx=3)
        self._button(actions, "Select all", lambda: self.select_scope("all")).pack(side="left", padx=3)
        self._button(actions, "Clear", lambda: self.select_scope("none")).pack(side="left", padx=3)

        self.progress = ttk.Progressbar(actions, mode="determinate", maximum=100,
                                        style="Thin.Horizontal.TProgressbar", length=240)
        self.progress.pack(side="left", padx=14)
        self.progress_text = self._label(actions, "", size=7, fg=MUTED, bg=CARD)
        self.progress_text.pack(side="left")

        options = tk.Frame(right, bg=BG)
        options.pack(fill="x", pady=(8, 0))
        self.rotate_var = tk.BooleanVar(value=bool(self.settings.get("rotate_custom_data")))
        tk.Checkbutton(options, text=" Rotate navdata → Custom Data/Rotate", variable=self.rotate_var,
                       command=self.toggle_rotate_mode, bg=BG, fg=MUTED, activebackground=BG,
                       activeforeground=TEXT, selectcolor=CARD2, font=(UI_FONT, 8),
                       highlightthickness=0, bd=0).pack(side="left")
        self._label(options, "   Keep backups:", size=8, fg=MUTED).pack(side="left")
        self.keep_var = tk.StringVar(value=self._keep_label())
        keep_menu = tk.OptionMenu(options, self.keep_var, "1", "2", "3", "5", "All",
                                  command=self.set_keep_backups)
        keep_menu.configure(bg=CARD2, fg=TEXT, activebackground=LINE, activeforeground=TEXT,
                            bd=0, highlightthickness=0, font=(UI_FONT, 8), padx=6)
        keep_menu["menu"].configure(bg=BG2, fg=TEXT, activebackground=ACCENT_DEEP,
                                    activeforeground=TEXT, font=(UI_FONT, 8))
        keep_menu.pack(side="left", padx=(4, 0))
        self._label(options, "Aircraft targets are detected in <root>/Aircraft/", size=7, fg=MUTED).pack(side="right")

        checklist_wrap = tk.Frame(right, bg=BG, highlightbackground=LINE, highlightthickness=1)
        checklist_wrap.pack(fill="both", expand=True, pady=(8, 0))
        self.canvas = tk.Canvas(checklist_wrap, bg=BG, highlightthickness=0)
        scrollbar = tk.Scrollbar(checklist_wrap, orient="vertical", command=self.canvas.yview, width=10)
        self.inner = tk.Frame(self.canvas, bg=BG)
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(1, width=e.width))
        for widget in (self.canvas, self.inner):
            widget.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", self._on_wheel))
            widget.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

        log_wrap = tk.Frame(right, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        log_wrap.pack(fill="x", pady=(10, 0))
        log_head = tk.Frame(log_wrap, bg=CARD)
        log_head.pack(fill="x", padx=10, pady=(6, 0))
        self._label(log_head, "CLASSIFICATION & INSTALL LOG", size=7, weight="bold", fg=MUTED, bg=CARD).pack(side="left")
        self._button(log_head, "Clear log", self.clear_log, size=7).pack(side="right")
        self.log_text = tk.Text(log_wrap, height=8, bg="#060f16", fg="#9fb6c5", font=(MONO, 8),
                                relief="flat", wrap="word", insertbackground=ACCENT, bd=0,
                                padx=10, pady=6)
        self.log_text.pack(fill="x", padx=8, pady=(2, 8))
        self.log_text.tag_configure("success", foreground=OK)
        self.log_text.tag_configure("warn", foreground=WARN)
        self.log_text.tag_configure("error", foreground=BAD)
        self.log_text.tag_configure("info", foreground="#9fb6c5")
        self.log_text.tag_configure("accent", foreground=ACCENT)
        self.log_text.configure(state="disabled")

    def _on_wheel(self, event):
        delta = -1 if getattr(event, "delta", 0) > 0 else 1
        self.canvas.yview_scroll(delta, "units")

    # ---------------- log & queue ----------------
    def log(self, level: str, message: str) -> None:
        prefix = {"success": "OK ", "warn": "!  ", "error": "X  ", "info": ">  "}.get(level, ">  ")
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] {prefix}{message}\n", level)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        print(f"[{stamp}] {message}")

    def clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def post(self, fn, *args):
        self.ui_queue.put((fn, args))

    def _drain_queue(self):
        try:
            while True:
                fn, args = self.ui_queue.get_nowait()
                try:
                    fn(*args)
                except Exception as exc:
                    print(f"UI callback failed: {exc}")
        except queue.Empty:
            pass
        self.root.after(80, self._drain_queue)

    # ---------------- root handling ----------------
    def auto_detect_root(self):
        found = []
        for candidate in xplane_candidates():
            ok, _ = validate_xp_root(candidate)
            if ok:
                found.append(candidate)
        unique = []
        for path in found:
            if path not in unique:
                unique.append(path)
        if unique:
            self.set_root(unique[0])
            if len(unique) > 1:
                self.log("info", f"Other X-Plane 12 folders found: {', '.join(str(p) for p in unique[1:4])}")
        else:
            self.log("warn", "X-Plane 12 not found automatically. Click Change next to the root path.")

    def choose_root(self):
        initial = str(self.xp_root) if self.xp_root else str(Path.home())
        chosen = filedialog.askdirectory(title="Select the X-Plane 12 folder", initialdir=initial)
        if chosen:
            self.set_root(Path(chosen))

    def set_root(self, path: Path, quiet: bool = False):
        ok, messages = validate_xp_root(path)
        if not ok:
            if not quiet:
                messagebox.showerror("Invalid X-Plane 12 folder",
                                     "This folder does not look like an X-Plane 12 install.\n\n"
                                     + "\n".join(f"• {m}" for m in messages))
            self.log("error", f"Rejected root {path}: " + "; ".join(messages))
            return
        for msg in messages:
            self.log("warn" if "missing" in msg.lower() else "info", msg)
        self.xp_root = path
        self.root_var.set(short_path(str(path), 62))
        self.root_path.configure(text=short_path(str(path), 52))
        self.root_state.configure(text="Ready · " + " · ".join(messages), fg=OK)
        self.settings["xp12_root"] = str(path)
        save_settings(self.settings)
        self.aircraft = scan_aircraft(path)
        self.log("success", f"X-Plane 12 root set: {path} ({len(self.aircraft)} aircraft detected)")
        for ds in self.datasets:
            resolve_dataset(ds, self.xp_root, self.aircraft, self.settings)
        self.refresh_view()

    def open_custom_data(self):
        if not self.xp_root:
            messagebox.showinfo("No root", "Select your X-Plane 12 folder first.")
            return
        target = self.xp_root / "Custom Data"
        self.open_path(target if target.is_dir() else self.xp_root)

    @staticmethod
    def open_path(path):
        try:
            if IS_WIN:
                os.startfile(str(path))  # type: ignore[attr-defined]
            elif IS_MAC:
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except Exception as exc:
            print(f"Cannot open {path}: {exc}")

    # ---------------- library / scanning ----------------
    def _on_drop(self, event):
        try:
            items = self.root.tk.splitlist(event.data)
        except Exception:
            items = [event.data]
        self.add_paths([Path(i) for i in items])

    def browse_zips(self):
        paths = filedialog.askopenfilenames(
            title="Select AIRAC package(s)",
            filetypes=[("ZIP archives", "*.zip"), ("All files", "*.*")])
        if paths:
            self.add_paths([Path(p) for p in paths])

    def browse_folder(self):
        folder = filedialog.askdirectory(title="Select a folder that contains AIRAC .zip files")
        if folder:
            self.add_paths([Path(folder)])

    def clear_library(self):
        for entry in self.archives:
            entry.get("archive") and entry["archive"].close()
        self.archives.clear()
        self.datasets.clear()
        self.lib_list.delete(0, "end")
        self.progress.configure(value=0)
        self.progress_text.configure(text="")
        self.log("warn", "Library cleared. Files on disk were not touched.")
        self.refresh_view()

    def add_paths(self, paths: list):
        if self.busy:
            messagebox.showinfo("Busy", "Wait for the current job to finish.")
            return
        zips = expand_inputs([str(p) for p in paths])
        if not zips:
            self.log("warn", "No .zip files found in the selection.")
            return
        self.busy = True
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        self.progress_text.configure(text="Scanning packages…")
        threading.Thread(target=self._scan_worker, args=(zips,), daemon=True).start()

    def _scan_worker(self, zips: list):
        found = []
        for zpath in zips:
            if any(a["path"] == zpath for a in self.archives if a["path"]):
                self.post(self.log, "info", f"{zpath.name} is already loaded.")
                continue
            self.post(self.log, "info", f"Scanning {zpath.name} ({fmt_bytes(zpath.stat().st_size)})…")
            try:
                archive = Archive(zpath)
            except (ArchiveError, OSError) as exc:
                self.post(self.log, "error", str(exc))
                continue
            try:
                datasets = scan_archive(archive, self.registry, self.post_log)
            except Exception as exc:
                self.post(self.log, "error", f"Scan failed for {zpath.name}: {exc}")
                archive.close()
                continue
            entry = {"path": zpath, "label": zpath.name, "datasets": len(datasets),
                     "cycle": max((d.target_cycle for d in datasets), default=""),
                     "archive": archive}
            found.append((entry, datasets))
        self.post(self._finish_scan, found)

    def post_log(self, level, message):
        self.post(self.log, level, message)

    def _finish_scan(self, found: list):
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.progress.configure(value=0)
        self.progress_text.configure(text="")
        self.busy = False
        if not found:
            self.refresh_view()
            return
        self.aircraft = scan_aircraft(self.xp_root) if self.xp_root else []
        for entry, datasets in found:
            self.archives.append(entry)
            for ds in datasets:
                resolve_dataset(ds, self.xp_root, self.aircraft, self.settings)
            self.log("success", f"{entry['label']}: {len(datasets)} dataset(s) classified "
                                f"({fmt_bytes(entry['path'].stat().st_size)}).")
            for ds in datasets:
                self.log("info", f"  {ds.rule['name']} · {cycle_label(ds.target_cycle)} · "
                                 f"root '{ds.source_root}' · {len(ds.files)} files → {ds.dest_rel}")
                self.log("info", f"    {ds.reasons[0]}")
            self.datasets.extend(datasets)
        self._drop_duplicates()
        self.refresh_view()

    def rescan(self):
        if self.busy or not self.archives:
            return
        paths = [a["path"] for a in self.archives]
        for entry in self.archives:
            entry.get("archive") and entry["archive"].close()
        self.archives.clear()
        self.datasets.clear()
        self.lib_list.delete(0, "end")
        self.add_paths(paths)

    def _drop_duplicates(self):
        for ds in self.datasets:
            ds.duplicate = False
        seen = {}
        for ds in self.datasets:
            key = str(ds.dest).lower() if ds.dest else ds.key
            other = seen.get(key)
            if other is None:
                seen[key] = ds
                continue
            keep, drop = (ds, other) if ds.target_cycle > other.target_cycle else (other, ds)
            drop.duplicate = True
            seen[key] = keep
            self.log("warn", f"Duplicate target {keep.dest_rel}: kept {keep.archive_label} "
                             f"{cycle_label(keep.target_cycle)}, skipped {drop.archive_label} "
                             f"{cycle_label(drop.target_cycle)}.")
        self.datasets = [d for d in self.datasets if not d.duplicate]

    # ---------------- selection / install ----------------
    def toggle_rotate_mode(self):
        self.settings["rotate_custom_data"] = bool(self.rotate_var.get())
        save_settings(self.settings)
        state = "Custom Data/Rotate" if self.rotate_var.get() else "inside the aircraft folder"
        self.log("info", f"Rotate packages now install {state}.")
        for ds in self.datasets:
            resolve_dataset(ds, self.xp_root, self.aircraft, self.settings)
        self.refresh_view()

    def _keep_label(self) -> str:
        try:
            value = max(0, int(self.settings.get("keep_backups", 2)))
        except (TypeError, ValueError):
            value = 2
        return "All" if value == 0 else str(value)

    def set_keep_backups(self, label: str):
        value = 0 if label == "All" else int(label)
        self.settings["keep_backups"] = value
        save_settings(self.settings)
        self.log("info", f"Keep backups: {'all' if value == 0 else value} per target.")

    def select_scope(self, scope: str):
        for ds in self.datasets:
            if scope == "core":
                ds.selected = ds.rule.get("group") == "core"
            elif scope == "all":
                ds.selected = ds.status != "not_installed"
            else:
                ds.selected = False
        self.refresh_view()

    def do_install(self):
        if self.busy:
            return
        if not self.xp_root:
            messagebox.showwarning("No X-Plane folder", "Select your X-Plane 12 root folder first.")
            return
        targets = [d for d in self.datasets if d.selected]
        if not targets:
            messagebox.showwarning("No targets", "Tick at least one target to install.")
            return
        current = sum(1 for d in targets if d.status == "current" and d.installed_cycle)
        note = ""
        if current:
            note = (f"\n\n{current} target(s) already show the target cycle and will be replaced "
                    "with a fresh backup.")
        if not messagebox.askyesno(
                "Install navdata?",
                f"Install {len(targets)} target(s):\n\n"
                + "\n".join(f"• {d.rule['name']} → {d.dest_rel}" for d in targets[:12])
                + ("\n…" if len(targets) > 12 else "")
                + "\n\nExisting folders are backed up first." + note):
            return
        self.busy = True
        self.install_btn.configure(state="disabled", text="Installing…")
        self.progress.configure(value=0)
        threading.Thread(target=self._install_worker, args=(targets,), daemon=True).start()

    def _install_worker(self, targets: list):
        total = len(targets)
        ok_count = 0
        for index, ds in enumerate(targets):
            base = index / total * 100
            span = 100 / total

            def progress(fraction, text, _base=base, _span=span, _ds=ds):
                self.post(self._set_progress, _base + fraction * _span, f"{_ds.rule['name']}: {text}")

            before = ds.installed_cycle
            ds.last_backup = ""
            success = install_dataset(ds, self.post_log, progress,
                                      self.settings.get("keep_backups", 2))
            if success:
                ok_count += 1
                if ds.last_backup:
                    self.backups.append(ds.last_backup)
                was = cycle_label(before) if before else "no data"
                self.post(self.log, "success",
                          f"{ds.rule['name']}: {was} → {cycle_label(ds.installed_cycle)}")
        self.post(self._install_done, ok_count, total)

    def _set_progress(self, value, text):
        self.progress.configure(value=value)
        self.progress_text.configure(text=text[:64])

    def _install_done(self, ok_count, total):
        self.busy = False
        self.progress.configure(value=100 if total else 0)
        self.progress_text.configure(text=f"{ok_count}/{total} installed")
        self.install_btn.configure(state="normal")
        self.aircraft = scan_aircraft(self.xp_root) if self.xp_root else []
        for ds in self.datasets:
            if ds.rule.get("group") == "aircraft":
                detected = find_aircraft(ds.rule, self.aircraft)
                if detected:
                    ds.aircraft_folder = detected
            resolve_dataset(ds, self.xp_root, self.aircraft, self.settings)
        self.refresh_view()
        if ok_count == total:
            self.log("success", f"All {total} target(s) installed.")
        else:
            self.log("warn", f"{ok_count}/{total} target(s) installed. See the log above.")
        messagebox.showinfo("Install finished",
                            f"Installed {ok_count} of {total} target(s).\n"
                            "Backups are next to each destination folder.")

    def locate_aircraft(self, ds: Dataset):
        if not self.xp_root:
            return
        base = self.xp_root / "Aircraft"
        chosen = filedialog.askdirectory(title=f"Locate the {ds.rule['name']} aircraft folder",
                                         initialdir=str(base) if base.is_dir() else str(self.xp_root))
        if not chosen:
            return
        try:
            rel = Path(chosen).resolve().relative_to(base.resolve()).as_posix()
        except ValueError:
            rel = ""
        if not rel or rel == ".":
            messagebox.showerror("Wrong folder", "Choose an aircraft folder inside <XP12>/Aircraft/.")
            return
        ds.aircraft_folder = rel
        resolve_dataset(ds, self.xp_root, self.aircraft, self.settings)
        self.log("info", f"{ds.rule['name']} mapped to Aircraft/{rel}")
        self.refresh_view()

    # ---------------- rendering ----------------
    def refresh_view(self):
        self._update_library()
        self._update_stats()
        self._render_checklist()

    def _update_library(self):
        self.lib_list.delete(0, "end")
        for entry in self.archives:
            size = fmt_bytes(entry["path"].stat().st_size) if entry["path"].exists() else "?"
            self.lib_list.insert("end", f"{entry['label']}  ({size})")
            self.lib_list.insert("end", f"    {entry['datasets']} dataset(s) · {cycle_label(entry['cycle'])}")
        if not self.archives:
            self.lib_list.insert("end", "No packages loaded yet.")

    def _update_stats(self):
        if self.xp_root:
            native_rule = next(r for r in self.registry if r["id"] == "xp12-native")
            installed, _src = detect_installed_cycle(self.xp_root / "Custom Data", native_rule)
        else:
            installed = ""
        targets = [d.target_cycle for d in self.datasets if d.target_cycle]
        self.stat_labels["target"].configure(text=cycle_label(max(targets)) if targets else "—")
        self.stat_labels["installed"].configure(
            text=cycle_label(installed) if installed else "—",
            fg=OK if installed and targets and installed == max(targets) else TEXT)
        ready = sum(1 for d in self.datasets if d.status == "current")
        self.stat_labels["ready"].configure(text=f"{ready}/{len(self.datasets)}")
        self.stat_labels["backups"].configure(text=str(len(self.backups)))
        selected = sum(1 for d in self.datasets if d.selected)
        self.install_btn.configure(text=f"Install selected ({selected})",
                                   state="normal" if selected and not self.busy else "disabled")
        if self.xp_root:
            detected = [name for name, hits in detect_native_compat(self.aircraft) if hits]
            if detected:
                text = "native also updates: " + " · ".join(detected[:3])
                if len(detected) > 3:
                    text += " · …"
            else:
                text = ("ToLiss · Zibo · X-Crafts · CL650 · FF777v2 · Q4XP · iniBuilds · Thranda "
                        "read native data")
            self.compat_label.configure(text=text)
        else:
            self.compat_label.configure(text="")


    def _section(self, title, subtitle, count):
        wrap = tk.Frame(self.inner, bg=BG)
        wrap.pack(fill="x", padx=10, pady=(12, 4))
        line = tk.Frame(wrap, bg=BG)
        line.pack(fill="x")
        self._label(line, title, size=8, weight="bold", fg=TEXT).pack(side="left")
        self._label(line, f"  {count}", size=8, fg=ACCENT).pack(side="left")
        self._label(line, subtitle, size=7, fg=MUTED).pack(side="right")

    def _render_checklist(self):
        for child in self.inner.winfo_children():
            child.destroy()
        if not self.datasets:
            empty = tk.Frame(self.inner, bg=BG)
            empty.pack(fill="both", expand=True, pady=40)
            self._label(empty, "No packages loaded", size=11, weight="bold", fg=TEXT).pack()
            self._label(empty, "Add your AIRAC .zip (or a folder of zips) on the left. "
                               "The app will find the native navdata, GNS430 data and aircraft add-ons by their file signatures.",
                       size=8, fg=MUTED, wrap=620, justify="center").pack(pady=6)
            return
        core = [d for d in self.datasets if d.rule.get("group") == "core"]
        aircraft = [d for d in self.datasets if d.rule.get("group") != "core"]
        self._section("CORE SIMULATOR", "native Custom Data · GNS430 · STSFF", len(core))
        if core:
            for ds in core:
                self._dataset_row(ds)
        else:
            self._label(self.inner, "No simulator-level dataset found in these packages.",
                        size=8, fg=MUTED).pack(anchor="w", padx=18, pady=4)

        self._section("DETECTED AIRCRAFT ADD-ONS",
                      f"scan of {self.xp_root / 'Aircraft' if self.xp_root else 'Aircraft/'}", len(aircraft))
        if aircraft:
            for ds in aircraft:
                self._dataset_row(ds)
        else:
            self._label(self.inner, "No aircraft-specific dataset found. ToLiss, Zibo, X-Crafts and "
                                    "HotStart CL650 use the native core update.",
                        size=8, fg=MUTED, wrap=820).pack(anchor="w", padx=18, pady=4)
        tk.Frame(self.inner, bg=BG, height=8).pack(fill="x")

    def _dataset_row(self, ds: Dataset):
        dim = ds.status == "not_installed"
        bg = CARD_DIM if dim else CARD
        text_fg = MUTED if dim else TEXT
        chip_text, chip_fg = STATUS_META.get(ds.status, ("Unknown", MUTED))
        row = tk.Frame(self.inner, bg=bg, highlightbackground=ACCENT if ds.selected else LINE,
                       highlightthickness=1)
        row.pack(fill="x", padx=10, pady=3)
        row.grid_columnconfigure(1, weight=1)

        var = tk.BooleanVar(value=ds.selected)

        def on_toggle(_ds=ds, _var=var):
            _ds.selected = bool(_var.get())
            if _ds.selected and _ds.status == "not_installed":
                self.log("warn", f"{_ds.rule['name']} is not installed. Install will use the default "
                                 f"folder '{_ds.rule.get('fallback_folder')}'.")
            self.refresh_view()

        tk.Checkbutton(row, variable=var, command=on_toggle, bg=bg, activebackground=bg,
                       selectcolor=ACCENT_DEEP, bd=0, highlightthickness=0,
                       fg=text_fg).grid(row=0, column=0, rowspan=3, padx=(8, 2), pady=8, sticky="n")

        info = tk.Frame(row, bg=bg)
        info.grid(row=0, column=1, rowspan=3, sticky="nsew", padx=4, pady=7)
        head = tk.Frame(info, bg=bg)
        head.pack(fill="x")
        self._label(head, ds.rule["name"], size=9, weight="bold", fg=text_fg, bg=bg).pack(side="left")
        self._label(head, f"  {len(ds.files)} files", size=7, fg=MUTED, bg=bg).pack(side="left", padx=(6, 0))
        self._label(head, f"{ds.archive_label} · {ds.source_root}", size=7, fg=MUTED, bg=bg).pack(side="right")
        self._label(info, f"→ {ds.dest_rel}", size=7, mono=True,
                    fg=ACCENT if not dim else MUTED, bg=bg, wrap=560).pack(anchor="w")
        self._label(info, ds.reasons[0] if ds.reasons else "", size=7, fg=MUTED, bg=bg, wrap=560).pack(anchor="w")
        if ds.rule.get("ui_note"):
            self._label(info, ds.rule["ui_note"], size=7, fg=MUTED if dim else INFO,
                        bg=bg, wrap=560).pack(anchor="w")

        meta = tk.Frame(row, bg=bg)
        meta.grid(row=0, column=2, rowspan=3, sticky="ne", padx=(4, 10), pady=7)
        chip_row = tk.Frame(meta, bg=bg)
        chip_row.pack(anchor="e")
        tk.Label(chip_row, text=f" {chip_text} ", bg=ACCENT_DEEP if chip_fg == ACCENT else BG2,
                 fg=chip_fg, font=(UI_FONT, 7, "bold")).pack(side="left")
        inst = cycle_label(ds.installed_cycle) if ds.installed_cycle else "none"
        self._label(chip_row, f"  {inst}  →  {ds.target_label}", size=7, mono=True, fg=MUTED, bg=bg).pack(side="left")

        btn_row = tk.Frame(meta, bg=bg)
        btn_row.pack(anchor="e", pady=(4, 0))
        if ds.status == "not_installed":
            self._label(btn_row, "not in Aircraft/", size=7, fg=BAD, bg=bg).pack(side="left", padx=(0, 4))
            self._button(btn_row, "Locate…", lambda d=ds: self.locate_aircraft(d), size=7).pack(side="left")
        if self.xp_root and ds.dest and Path(ds.dest).is_dir():
            self._button(btn_row, "Open folder", lambda d=ds: self.open_path(d.dest), size=7).pack(side="left", padx=3)
        if len(ds.options) > 1:
            current = ds.rule["name"]
            var_rule = tk.StringVar(value=current)
            menu = tk.OptionMenu(btn_row, var_rule, *[r["name"] for r in ds.options],
                                 command=lambda choice, d=ds: self._reclassify(d, choice))
            menu.configure(bg=CARD2, fg=MUTED, activebackground=LINE, activeforeground=TEXT,
                           bd=0, highlightthickness=0, font=(UI_FONT, 7), anchor="e")
            menu["menu"].configure(bg=BG2, fg=TEXT, activebackground=ACCENT_DEEP,
                                   activeforeground=TEXT, font=(UI_FONT, 8))
            menu.pack(side="left", padx=3)

    def _reclassify(self, ds: Dataset, rule_name: str):
        rule = next((r for r in ds.options if r["name"] == rule_name), None)
        if not rule:
            return
        reclassify(ds, rule, self.xp_root, self.aircraft, self.settings)
        self.log("info", f"Target changed: {ds.rule['name']} → {ds.dest_rel}")
        self.refresh_view()


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in ("--scan", "-s"):
        if len(sys.argv) < 3:
            print("Usage: XP12-AIRAC-Manager.py --scan <zip-or-folder> [...]")
            return 2
        return cli_scan(sys.argv[2:])
    if HAS_DND:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    XP12AIRACManager(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
