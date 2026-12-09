#!/usr/bin/env python3
"""
Cross-platform TRAE / TRAE CN Session Migrator & Markdown Exporter
Built-in zero-dependency process memory SQLCipher key extractor for Windows, Linux/WSL2, and macOS.
"""

import argparse
import ctypes
from ctypes import wintypes
import glob
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


SYS_PREFIXES = (
    "# MCP Server Instructions",
    "The following MCP servers",
    "## code_mode",
    "The following skills are available",
    "When a skill is relevant",
)

KEY_CACHE_FILE = Path.home() / ".trae-session-migrator" / "keys.json"
HEX_KEY_PATTERNS = [
    re.compile(rb"x'([0-9a-fA-F]{64})'"),
    re.compile(rb'"([0-9a-fA-F]{64})"'),
    re.compile(rb"enc_key[\x22\x27:=\s]+([0-9a-fA-F]{64})"),
]


def detect_platform_dbs():
    """Auto-detect all existing TRAE / TRAE CN ai-agent database.db paths on current OS."""
    sys_name = platform.system().lower()
    home = Path.home()
    candidates = []

    if sys_name == "windows":
        appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        for app_dir in ("Trae CN", "Trae"):
            candidates.append(appdata / app_dir / "ModularData" / "ai-agent" / "database.db")
    elif sys_name == "darwin":
        app_sup = home / "Library" / "Application Support"
        for app_dir in ("Trae CN", "Trae"):
            candidates.append(app_sup / app_dir / "ModularData" / "ai-agent" / "database.db")
    else:
        for srv_dir in (".trae-cn-server", ".trae-server"):
            candidates.append(home / srv_dir / "ai-agent" / "database.db")
        for cfg_dir in (".config/Trae CN", ".config/Trae"):
            candidates.append(home / cfg_dir / "ModularData" / "ai-agent" / "database.db")

    return [str(p) for p in candidates if p.exists() and p.is_file()]


def check_wsl2_dbs_from_windows():
    """On Windows, optionally check if WSL2 exists and contains remote server DBs (read-only check)."""
    if platform.system().lower() != "windows" or not shutil.which("wsl"):
        return []
    try:
        res = subprocess.run(["wsl", "-l", "-q"], capture_output=True, timeout=5)
        if res.returncode != 0:
            return []
        raw = res.stdout.replace(b"\x00", b"").decode("utf-8", errors="ignore")
        distros = [line.strip() for line in raw.splitlines() if line.strip()]
        wsl_hits = []
        for distro in distros:
            cmd = "ls -lh /root/.trae*-server/ai-agent/database.db /home/*/.trae*-server/ai-agent/database.db 2>/dev/null || true"
            r = subprocess.run(
                ["wsl", "-d", distro, "-u", "root", "bash", "-lc", cmd],
                capture_output=True,
                text=True,
                timeout=8,
            )
            for line in r.stdout.strip().splitlines():
                if "database.db" in line:
                    wsl_hits.append(f"[WSL2: {distro}] {line.strip()}")
        return wsl_hits
    except Exception:
        return []


def load_cached_keys():
    """Load keys from ~/.trae-session-migrator/keys.json, TwinSwitch cache, and TRAE_DB_KEY env."""
    home = Path.home()
    key_candidates = []

    env_k = os.environ.get("TRAE_DB_KEY", "").strip()
    if re.fullmatch(r"[0-9a-fA-F]{64}", env_k):
        key_candidates.append(env_k.lower())

    if KEY_CACHE_FILE.exists():
        try:
            data = json.loads(KEY_CACHE_FILE.read_text(encoding="utf-8"))
            for k in data.get("keys", []):
                if isinstance(k, str) and re.fullmatch(r"[0-9a-fA-F]{64}", k):
                    key_candidates.append(k.lower())
        except Exception:
            pass

    for p in glob.glob(str(home / ".twin-switch" / "trae" / "*.json")):
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8", errors="ignore"))
            k = data.get("enc_key") or data.get("key")
            if isinstance(k, str) and re.fullmatch(r"[0-9a-fA-F]{64}", k):
                key_candidates.append(k.lower())
        except Exception:
            pass

    return list(dict.fromkeys(key_candidates))


def save_verified_keys(new_keys):
    """Persist verified keys locally so subsequent runs work after TRAE is closed."""
    existing = load_cached_keys()
    merged = list(dict.fromkeys(existing + [k.lower() for k in new_keys]))
    KEY_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    KEY_CACHE_FILE.write_text(
        json.dumps({"updated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "keys": merged}, indent=2),
        encoding="utf-8",
    )
    print(f"[KEY CACHE] Saved {len(merged)} verified key(s) to {KEY_CACHE_FILE}")


def _scan_bytes_for_keys(buf, out_set):
    for pat in HEX_KEY_PATTERNS:
        for m in pat.finditer(buf):
            cand = m.group(1).decode("ascii").lower()
            if len(set(cand)) > 4:
                out_set.add(cand)


def _extract_keys_windows():
    """Zero-dependency Windows process memory scanner using kernel32 via ctypes."""
    PROCESS_VM_READ = 0x0010
    PROCESS_QUERY_INFORMATION = 0x0400
    MEM_COMMIT = 0x1000
    PAGE_NOACCESS = 0x01
    PAGE_GUARD = 0x100

    class MEMORY_BASIC_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BaseAddress", ctypes.c_void_p),
            ("AllocationBase", ctypes.c_void_p),
            ("AllocationProtect", wintypes.DWORD),
            ("RegionSize", ctypes.c_size_t),
            ("State", wintypes.DWORD),
            ("Protect", wintypes.DWORD),
            ("Type", wintypes.DWORD),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(MEMORY_BASIC_INFORMATION), ctypes.c_size_t]
    kernel32.VirtualQueryEx.restype = ctypes.c_size_t
    kernel32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    kernel32.ReadProcessMemory.restype = wintypes.BOOL

    pids = []
    try:
        out = subprocess.check_output(["tasklist", "/FO", "CSV", "/NH"], text=True, errors="ignore")
        for line in out.splitlines():
            parts = [p.strip('"') for p in line.split(",")]
            if len(parts) >= 2 and "trae" in parts[0].lower() and parts[1].isdigit():
                pids.append((parts[0], int(parts[1])))
    except Exception as e:
        print(f"[WARN] tasklist failed: {e}")
        return set()

    if not pids:
        print("[WARN] No running Trae / Trae CN processes found on Windows.")
        return set()

    print(f"[MEM SCAN] Scanning {len(pids)} Windows TRAE process(es)...")
    candidates = set()
    mbi = MEMORY_BASIC_INFORMATION()
    mbi_size = ctypes.sizeof(mbi)
    max_addr = 0x7FFFFFFFFFFF if sys.maxsize > 2**32 else 0x7FFFFFFF

    for proc_name, pid in pids:
        h_proc = kernel32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
        if not h_proc:
            continue
        addr = 0
        while addr < max_addr:
            res = kernel32.VirtualQueryEx(h_proc, ctypes.c_void_p(addr), ctypes.byref(mbi), mbi_size)
            if not res:
                break
            region_size = mbi.RegionSize or 0x1000
            readable = (
                mbi.State == MEM_COMMIT
                and not (mbi.Protect & PAGE_NOACCESS)
                and not (mbi.Protect & PAGE_GUARD)
                and region_size <= 64 * 1024 * 1024
            )
            if readable:
                buf = ctypes.create_string_buffer(region_size)
                bytes_read = ctypes.c_size_t(0)
                if kernel32.ReadProcessMemory(h_proc, ctypes.c_void_p(addr), buf, region_size, ctypes.byref(bytes_read)):
                    if bytes_read.value > 0:
                        _scan_bytes_for_keys(buf.raw[: bytes_read.value], candidates)
            addr += region_size
        kernel32.CloseHandle(h_proc)

    return candidates


def _extract_keys_linux():
    """Zero-dependency Linux / WSL2 /proc/<pid>/mem scanner."""
    pids = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore").lower()
            if any(k in cmdline for k in ("trae", "ai-agent")):
                pids.append((pid, cmdline[:60].strip()))
        except Exception:
            continue

    if not pids:
        print("[WARN] No running Trae / trae-server / ai-agent processes found in /proc.")
        return set()

    print(f"[MEM SCAN] Scanning {len(pids)} Linux/WSL2 TRAE process(es)...")
    candidates = set()
    for pid, cmd in pids:
        maps_path = Path(f"/proc/{pid}/maps")
        mem_path = Path(f"/proc/{pid}/mem")
        try:
            maps_lines = maps_path.read_text(encoding="utf-8", errors="ignore").splitlines()
            with mem_path.open("rb", buffering=0) as mem_f:
                for line in maps_lines:
                    parts = line.split()
                    if len(parts) < 2 or "r" not in parts[1]:
                        continue
                    if len(parts) >= 6 and parts[5].startswith(("/dev/", "[vvar]", "[vdso]", "[vsyscall]")):
                        continue
                    start_s, end_s = parts[0].split("-")
                    start, end = int(start_s, 16), int(end_s, 16)
                    size = end - start
                    if size <= 0 or size > 128 * 1024 * 1024:
                        continue
                    try:
                        mem_f.seek(start)
                        chunk = mem_f.read(size)
                        _scan_bytes_for_keys(chunk, candidates)
                    except Exception:
                        continue
        except PermissionError:
            print(f"[WARN] Permission denied reading /proc/{pid}/mem (try running with sudo/root).")
        except Exception:
            continue

    return candidates


def _extract_keys_macos():
    """macOS process memory / keychain scanner for TRAE."""
    candidates = set()
    for service in ("Trae CN", "Trae", "trae-cn", "trae"):
        try:
            out = subprocess.check_output(
                ["security", "find-generic-password", "-s", service, "-w"],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            if re.fullmatch(r"[0-9a-fA-F]{64}", out):
                candidates.add(out.lower())
        except Exception:
            pass

    try:
        ps_out = subprocess.check_output(["pgrep", "-fi", "trae"], text=True).strip()
        pids = [int(p) for p in ps_out.splitlines() if p.strip().isdigit()]
    except Exception:
        pids = []

    if pids and shutil.which("lldb"):
        print(f"[MEM SCAN] Scanning {len(pids)} macOS TRAE process(es) via lldb...")
        with tempfile.TemporaryDirectory() as tmpd:
            for pid in pids[:4]:
                core_file = os.path.join(tmpd, f"trae_{pid}.core")
                cmd = ["lldb", "-b", "-p", str(pid), "-o", f"process save-core {core_file}", "-o", "detach", "-o", "quit"]
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
                if os.path.exists(core_file):
                    with open(core_file, "rb") as f:
                        while True:
                            block = f.read(16 * 1024 * 1024)
                            if not block:
                                break
                            _scan_bytes_for_keys(block, candidates)
                    os.remove(core_file)
    elif not candidates:
        print("[WARN] Ensure Trae / Trae CN is running and Xcode Command Line Tools (lldb) are installed if keychain lookup misses.")

    return candidates


def extract_and_verify_keys(dbs):
    """Extract candidate keys from live TRAE process memory and verify against local database.db files."""
    sys_name = platform.system().lower()
    if sys_name == "windows":
        candidates = _extract_keys_windows()
    elif sys_name == "darwin":
        candidates = _extract_keys_macos()
    else:
        candidates = _extract_keys_linux()

    print(f"[MEM SCAN] Found {len(candidates)} candidate 64-hex string(s) in memory.")
    if not candidates:
        return []

    if not dbs:
        print("[WARN] No local database.db found to verify candidate keys against.")
        return sorted(candidates)

    verified = []
    with tempfile.TemporaryDirectory() as tmpd:
        for idx, db_path in enumerate(dbs):
            tmp_db = os.path.join(tmpd, f"test_{idx}.db")
            shutil.copy2(db_path, tmp_db)
            for k in sorted(candidates):
                try:
                    c = open_sqlcipher(tmp_db, k)
                    c.close()
                    print(f"[VERIFIED] Key {k[:8]}...{k[-8:]} unlocked {db_path}")
                    verified.append(k)
                except Exception:
                    continue

    verified = list(dict.fromkeys(verified))
    if verified:
        save_verified_keys(verified)
    else:
        print("[WARN] None of the memory candidates unlocked the local database. Ensure TRAE has an active chat session open.")
    return verified


def detect_logged_in_uids():
    """Scan local scope/storage JSON files to detect current active user_id(s)."""
    home = Path.home()
    sys_name = platform.system().lower()
    search_roots = [home / ".trae-cn", home / ".trae", home / ".trae-cn-server", home / ".trae-server"]

    if sys_name == "windows":
        appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        search_roots.extend([appdata / "Trae CN" / "User" / "globalStorage", appdata / "Trae" / "User" / "globalStorage"])
    elif sys_name == "darwin":
        app_sup = home / "Library" / "Application Support"
        search_roots.extend([app_sup / "Trae CN" / "User" / "globalStorage", app_sup / "Trae" / "User" / "globalStorage"])

    uids = set()
    for root in search_roots:
        if not root.exists():
            continue
        for p in root.rglob("*.json"):
            try:
                if p.stat().st_size > 200_000:
                    continue
                txt = p.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'"userId"\s*:\s*"(\d{6,25})"', txt):
                    uids.add(m.group(1))
            except Exception:
                continue
    return sorted(uids)


def open_sqlcipher(db_path, key_hex):
    """Open encrypted SQLCipher DB using python sqlcipher3."""
    try:
        import sqlcipher3
    except ImportError:
        print("[ERROR] Python package 'sqlcipher3' is not installed.")
        print("        Please run: pip install sqlcipher3-wheels")
        sys.exit(1)

    conn = sqlcipher3.connect(db_path)
    cur = conn.cursor()
    cur.execute(f"PRAGMA key = \"x'{key_hex}'\";")
    cur.execute("SELECT COUNT(*) FROM sqlite_master;").fetchone()
    return conn


def clean_user_text(raw_txt):
    """Strip system-injected XML tags and MCP prompt headers from user messages."""
    if not raw_txt:
        return ""
    m = re.search(r"<user_input>\s*(.*?)\s*</user_input>", raw_txt, flags=re.DOTALL)
    if m and m.group(1).strip():
        return m.group(1).strip()
    m2 = re.search(r"<agent_inbox_message[^>]*>\s*(.*?)\s*</agent_inbox_message>", raw_txt, flags=re.DOTALL)
    if m2 and m2.group(1).strip():
        return "[Scheduled Task] " + m2.group(1).strip()

    for tag in ("</system-reminder>", "</environment>", "</available_terminal>", "</skills>"):
        if tag in raw_txt:
            raw_txt = raw_txt.split(tag)[-1].strip()

    cleaned = re.sub(r"<([a-zA-Z0-9_-]+)(?:\s[^>]*)?>.*?</\1>", "", raw_txt, flags=re.DOTALL)
    cleaned = re.sub(r"<[^>]+>", "", cleaned).strip()
    if not cleaned or any(cleaned.startswith(p) for p in SYS_PREFIXES):
        return ""
    return cleaned


def clean_title(t):
    t = clean_user_text(t) if t else ""
    return re.sub(r"\s+", " ", t)[:60].strip()


def scan_db(db_path, keys):
    print("\n==========================================")
    print(f"[DB] {db_path} ({os.path.getsize(db_path):,} B)")
    conn = None
    matched_key = None

    with tempfile.TemporaryDirectory() as tmpd:
        tmp_db = os.path.join(tmpd, "scan_copy.db")
        shutil.copy2(db_path, tmp_db)
        for ext in ("-wal", "-shm"):
            if os.path.exists(db_path + ext):
                shutil.copy2(db_path + ext, tmp_db + ext)

        for k in keys:
            try:
                conn = open_sqlcipher(tmp_db, k)
                matched_key = k
                break
            except Exception:
                conn = None

        if not conn:
            print("  [STATUS] Encrypted. Run --extract-key while TRAE is open, or pass --key <64-hex>.")
            return

        print(f"  [STATUS] Decrypted OK (Key: {matched_key[:8]}...{matched_key[-8:]})")
        cur = conn.cursor()

        print("  [PROJECTS & ACCOUNTS]")
        for pid, uid, name, path in cur.execute("SELECT project_id, user_id, name, absolute_path FROM project ORDER BY user_id"):
            print(f"    uid={uid} | pid={pid} | name={name} | path={path}")

        print("  [SESSION COUNTS BY USER_ID]")
        for uid, cnt in cur.execute("""
            SELECT p.user_id, COUNT(s.session_id)
            FROM chat_session s
            LEFT JOIN project p ON s.project_id = p.project_id
            WHERE s.deleted_at = 0 OR s.deleted_at IS NULL
            GROUP BY p.user_id
        """):
            print(f"    uid={uid}: {cnt} active sessions in chat_session")

        try:
            srv_cnt = cur.execute("SELECT COUNT(DISTINCT session_id) FROM server_history_info").fetchone()[0]
            print(f"  [FALLBACK CACHE] server_history_info distinct sessions: {srv_cnt}")
        except Exception:
            pass
        conn.close()


def migrate_and_export(db_path, key_hex, target_uid, source_uids=None, export_dir=None, dry_run=False):
    ts = time.strftime("%Y%m%d_%H%M%S")
    backup_dir = Path(db_path).parent / f"backup_before_migrate_{ts}"
    backup_dir.mkdir(parents=True, exist_ok=True)

    for ext in ("", "-wal", "-shm"):
        src = Path(db_path + ext)
        if src.exists():
            shutil.copy2(src, backup_dir / src.name)
    print(f"[BACKUP] Saved full database snapshot to: {backup_dir}")

    work_db = backup_dir / "working_migrated.db"
    shutil.copy2(backup_dir / "database.db", work_db)
    for ext in ("-wal", "-shm"):
        if (backup_dir / f"database.db{ext}").exists():
            shutil.copy2(backup_dir / f"database.db{ext}", backup_dir / f"working_migrated.db{ext}")

    conn = open_sqlcipher(str(work_db), key_hex)
    cur = conn.cursor()

    new_projs = {
        path: pid
        for pid, path in cur.execute(
            "SELECT project_id, absolute_path FROM project WHERE user_id = ?", (target_uid,)
        ).fetchall()
        if path
    }

    if source_uids:
        placeholders = ",".join("?" for _ in source_uids)
        old_projs = cur.execute(
            f"SELECT project_id, user_id, name, absolute_path FROM project WHERE user_id IN ({placeholders})",
            source_uids,
        ).fetchall()
    else:
        old_projs = cur.execute(
            "SELECT project_id, user_id, name, absolute_path FROM project WHERE user_id != ?",
            (target_uid,),
        ).fetchall()

    merged_proj = 0
    rebound_proj = 0
    for old_pid, old_uid, name, path in old_projs:
        if path and path in new_projs:
            target_pid = new_projs[path]
            cur.execute("UPDATE chat_session SET project_id = ? WHERE project_id = ?", (target_pid, old_pid))
            sids = [r[0] for r in cur.execute("SELECT session_id FROM session_project WHERE project_id = ?", (old_pid,)).fetchall()]
            for sid in sids:
                exists = cur.execute(
                    "SELECT 1 FROM session_project WHERE project_id = ? AND session_id = ?", (target_pid, sid)
                ).fetchone()
                if not exists:
                    cur.execute(
                        "UPDATE session_project SET project_id = ? WHERE project_id = ? AND session_id = ?",
                        (target_pid, old_pid, sid),
                    )
                else:
                    cur.execute(
                        "DELETE FROM session_project WHERE project_id = ? AND session_id = ?", (old_pid, sid)
                    )
            cur.execute("DELETE FROM project WHERE project_id = ?", (old_pid,))
            merged_proj += 1
        else:
            fixed_name = name if (name and name != "empty") else (os.path.basename((path or "").rstrip("/\\")) or "Workspace")
            cur.execute("UPDATE project SET user_id = ?, name = ? WHERE project_id = ?", (target_uid, fixed_name, old_pid))
            rebound_proj += 1

    proj_name_map = {
        pid: (name or os.path.basename((path or "").rstrip("/\\")) or "Workspace")
        for pid, name, path in cur.execute("SELECT project_id, name, absolute_path FROM project").fetchall()
    }

    sessions = cur.execute("""
        SELECT session_id, project_id, session_title, created_at, updated_at
        FROM chat_session
        WHERE deleted_at = 0 OR deleted_at IS NULL
        ORDER BY updated_at DESC
    """).fetchall()

    exported_cnt = 0
    out_root = Path(export_dir) if export_dir else None
    if out_root:
        out_root.mkdir(parents=True, exist_ok=True)

    for idx, (sid, pid, raw_title, c_at, u_at) in enumerate(sessions, 1):
        title = clean_title(raw_title) or f"Session_{sid[:8]}"
        if title != raw_title:
            cur.execute("UPDATE chat_session SET session_title = ? WHERE session_id = ?", (title, sid))

        if out_root:
            pname = proj_name_map.get(pid, "Workspace")
            safe_proj = re.sub(r'[\\/:*?"<>|\r\n]+', "_", pname)[:32]
            safe_title = re.sub(r'[\\/:*?"<>|\r\n]+', "_", title)[:45] or sid[:8]

            msgs = cur.execute("""
                SELECT m.message_index, m.message_role, g.content
                FROM chat_message m
                LEFT JOIN chat_message_general g ON m.message_id = g.message_id
                WHERE m.session_id = ? AND (m.deleted_at = 0 OR m.deleted_at IS NULL)
                ORDER BY m.message_index ASC
            """, (sid,)).fetchall()

            proj_dir = out_root / safe_proj
            proj_dir.mkdir(parents=True, exist_ok=True)
            md_file = proj_dir / f"{idx:03d}_{safe_title}_{sid[:6]}.md"

            with md_file.open("w", encoding="utf-8") as f:
                f.write(f"# {title}\n\n- **Project**: `{pname}`\n- **Session ID**: `{sid}`\n- **Messages**: {len(msgs)}\n\n---\n\n")
                for m_idx, role, raw_c in msgs:
                    text_out = ""
                    if raw_c:
                        try:
                            arr = json.loads(raw_c)
                            if isinstance(arr, list):
                                parts = []
                                for item in arr:
                                    if isinstance(item, dict):
                                        txt = item.get("text_content") or item.get("text")
                                        if txt:
                                            parts.append(str(txt))
                                text_out = "\n".join(parts)
                            else:
                                text_out = str(raw_c)
                        except Exception:
                            text_out = str(raw_c)
                    if text_out.strip():
                        f.write(f"### [{m_idx}] {role}\n\n{text_out.strip()}\n\n---\n\n")
            exported_cnt += 1

    total_target_sessions = cur.execute("""
        SELECT COUNT(*) FROM chat_session s
        JOIN project p ON s.project_id = p.project_id
        WHERE p.user_id = ? AND (s.deleted_at = 0 OR s.deleted_at IS NULL)
    """, (target_uid,)).fetchone()[0]

    cur.close()
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    conn.close()

    if not dry_run:
        for ext in ("", "-wal", "-shm"):
            p = Path(db_path + ext)
            if p.exists():
                p.unlink()
        shutil.copy2(work_db, db_path)
        print(f"[SUCCESS] Replaced target database: {db_path}")
    else:
        print(f"[DRY-RUN] Skipped overwriting target DB. Migrated copy kept at: {work_db}")

    print(f"[SUMMARY] Merged projects: {merged_proj} | Rebound projects: {rebound_proj}")
    print(f"[SUMMARY] Total active sessions now bound to uid={target_uid}: {total_target_sessions}")
    if out_root:
        print(f"[SUMMARY] Exported {exported_cnt} Markdown files to: {out_root.resolve()}")


def main():
    parser = argparse.ArgumentParser(description="Cross-platform TRAE / TRAE CN Session Migrator with Auto Key Extraction")
    parser.add_argument("--extract-key", action="store_true", help="Extract & verify SQLCipher key from live TRAE process memory")
    parser.add_argument("--scan", action="store_true", help="Scan OS for TRAE databases, keys, and accounts")
    parser.add_argument("--db", type=str, help="Explicit path to database.db (auto-detected if omitted)")
    parser.add_argument("--key", type=str, help="64-char hex SQLCipher key (auto-discovered if omitted)")
    parser.add_argument("--target-uid", type=str, help="Target new account user_id to migrate sessions into")
    parser.add_argument("--source-uids", type=str, help="Comma-separated old user_ids (default: all non-target uids)")
    parser.add_argument("--migrate", action="store_true", help="Execute account migration and write back database.db")
    parser.add_argument("--export-md", type=str, help="Directory path to export all sessions as Markdown")
    parser.add_argument("--dry-run", action="store_true", help="Run migration on backup copy without replacing live DB")
    args = parser.parse_args()

    dbs = [args.db] if args.db else detect_platform_dbs()
    keys = [args.key.strip().lower()] if args.key else load_cached_keys()
    active_uids = detect_logged_in_uids()

    print(f"[ENV] OS: {platform.system()} ({platform.release()})")
    print(f"[ENV] Detected Active Local User IDs: {active_uids or 'None found in JSON configs'}")

    if args.extract_key or (not keys and not args.key):
        extracted = extract_and_verify_keys(dbs)
        keys = list(dict.fromkeys(keys + extracted))

    print(f"[ENV] Available Verified SQLCipher Keys: {len(keys)}")

    if args.extract_key and not args.scan and not args.migrate:
        for k in keys:
            print(f"  -> Key: {k}")
        return

    if args.scan or not args.migrate:
        if not dbs:
            print("[WARN] No local TRAE database.db found on this OS.")
        for db in dbs:
            scan_db(db, keys)

        wsl_hits = check_wsl2_dbs_from_windows()
        if wsl_hits:
            print("\n[WSL2 REMOTE DATABASES DETECTED]")
            for hit in wsl_hits:
                print(f"  {hit}")
            print("  -> Note: Run this script inside WSL2 directly to migrate WSL2 remote server sessions.")
        return

    if not args.target_uid:
        print("[ERROR] --target-uid is required when running --migrate.")
        sys.exit(1)
    if not dbs:
        print("[ERROR] No database.db found. Specify --db explicitly.")
        sys.exit(1)
    if not keys:
        print("[ERROR] No SQLCipher key available. Keep TRAE open and run --extract-key first.")
        sys.exit(1)

    src_list = [u.strip() for u in args.source_uids.split(",") if u.strip()] if args.source_uids else None
    for db in dbs:
        valid_key = None
        for k in keys:
            try:
                with tempfile.TemporaryDirectory() as tmpd:
                    tmp_db = os.path.join(tmpd, "check.db")
                    shutil.copy2(db, tmp_db)
                    c = open_sqlcipher(tmp_db, k)
                    c.close()
                valid_key = k
                break
            except Exception:
                continue
        if not valid_key:
            print(f"[SKIP] Could not decrypt {db} with available keys.")
            continue
        migrate_and_export(
            db_path=db,
            key_hex=valid_key,
            target_uid=args.target_uid.strip(),
            source_uids=src_list,
            export_dir=args.export_md,
            dry_run=args.dry_run,
        )


if __name__ == "__main__":
    main()
