#!/usr/bin/env python3
"""
Cross-platform TRAE / TRAE CN Session Migrator & Markdown Exporter
Supports: Windows (Native & WSL2 detection), macOS, Linux / Remote Server
"""

import argparse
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
from contextlib import closing
from pathlib import Path


SYS_PREFIXES = (
    "# MCP Server Instructions",
    "The following MCP servers",
    "## code_mode",
    "The following skills are available",
    "When a skill is relevant",
)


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


def auto_discover_key():
    """Search known local key caches or env var for 64-char hex SQLCipher key."""
    home = Path.home()
    key_candidates = []

    for p in glob.glob(str(home / ".twin-switch" / "trae" / "*.json")):
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8", errors="ignore"))
            k = data.get("enc_key") or data.get("key")
            if isinstance(k, str) and re.fullmatch(r"[0-9a-fA-F]{64}", k):
                key_candidates.append(k.lower())
        except Exception:
            pass

    env_k = os.environ.get("TRAE_DB_KEY", "").strip()
    if re.fullmatch(r"[0-9a-fA-F]{64}", env_k):
        key_candidates.insert(0, env_k.lower())

    return list(dict.fromkeys(key_candidates))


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

    if not re.fullmatch(r"[0-9a-fA-F]{64}", key_hex):
        raise ValueError("The SQLCipher key must contain 64 hexadecimal characters.")

    conn = sqlcipher3.connect(db_path)
    try:
        conn.execute(f"""PRAGMA key = "x'{key_hex}'";""")
        conn.execute("SELECT COUNT(*) FROM sqlite_master;").fetchone()
    except Exception:
        conn.close()
        raise
    return conn


def database_state(db_path):
    """Detect changes to the main file or WAL during a snapshot."""
    main = Path(db_path).stat()
    try:
        wal = Path(f"{db_path}-wal").stat()
    except FileNotFoundError:
        wal = None
    return tuple(
        (entry.st_ino, entry.st_size, entry.st_mtime_ns) if entry is not None else None
        for entry in (main, wal)
    )


def copy_database(db_path, destination, *, include_shm=False):
    before = database_state(db_path)
    shutil.copy2(db_path, destination)
    for extension in ("-wal", "-shm") if include_shm else ("-wal",):
        sidecar = Path(f"{db_path}{extension}")
        if sidecar.exists():
            shutil.copy2(sidecar, f"{destination}{extension}")
    if database_state(db_path) != before:
        raise RuntimeError(f"Database changed while copying {db_path}. Close TRAE and retry.")
    return before


def find_database_key(snapshot, keys):
    for key in keys:
        try:
            conn = open_sqlcipher(str(snapshot), key)
        except Exception:
            continue
        conn.close()
        return key
    return None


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
    with tempfile.TemporaryDirectory() as temp_dir:
        snapshot = Path(temp_dir) / "database.db"
        copy_database(db_path, snapshot)
        key = find_database_key(snapshot, keys)
        if key is None:
            print("  [STATUS] Encrypted. No matching key found. Supply a matching SQLCipher key.")
            return
        with closing(open_sqlcipher(str(snapshot), key)) as conn:
            print("  [STATUS] Decrypted OK")
            print_database_summary(conn)


def print_database_summary(conn):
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
    cur.close()


def migrate_and_export(db_path, key_hex, target_uid, source_uids=None, export_dir=None, dry_run=False):
    ts = time.strftime("%Y%m%d_%H%M%S")
    backup_dir = Path(tempfile.mkdtemp(prefix=f"backup_before_migrate_{ts}_", dir=Path(db_path).parent))
    backup_db = backup_dir / "database.db"
    original_state = copy_database(db_path, backup_db, include_shm=True)
    print(f"[BACKUP] Saved full database snapshot to: {backup_dir}")

    work_db = backup_dir / "working_migrated.db"
    copy_database(backup_db, work_db)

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
        if database_state(db_path) != original_state:
            raise RuntimeError(f"Database changed after backup: {db_path}. Close TRAE and retry.")
        with closing(open_sqlcipher(str(work_db), key_hex)) as source:
            with closing(open_sqlcipher(db_path, key_hex)) as destination:
                source.backup(destination, pages=-1, progress=check_write_lock)
        print(f"[SUCCESS] Updated target database: {db_path}")
    else:
        print(f"[DRY-RUN] Skipped overwriting target DB. Migrated copy kept at: {work_db}")

    print(f"[SUMMARY] Merged projects: {merged_proj} | Rebound projects: {rebound_proj}")
    print(f"[SUMMARY] Total active sessions now bound to uid={target_uid}: {total_target_sessions}")
    if out_root:
        print(f"[SUMMARY] Exported {exported_cnt} Markdown files to: {out_root.resolve()}")


def check_write_lock(status, remaining, total):
    # The backup API normally retries SQLITE_BUSY and SQLITE_LOCKED indefinitely.
    if status in (5, 6):
        raise RuntimeError("Database is locked. Close TRAE and retry.")


def main():
    parser = argparse.ArgumentParser(description="Cross-platform TRAE / TRAE CN Session Migrator")
    parser.add_argument("--scan", action="store_true", help="Scan OS for TRAE databases, keys, and accounts")
    parser.add_argument("--db", type=str, help="Explicit path to database.db (auto-detected if omitted)")
    parser.add_argument("--key", type=str, help="64-char hex SQLCipher key (auto-discovered if omitted)")
    parser.add_argument("--target-uid", type=str, help="Target new account user_id to migrate sessions into")
    parser.add_argument("--source-uids", type=str, help="Comma-separated old user_ids (default: all non-target uids)")
    parser.add_argument("--migrate", action="store_true", help="Execute account migration and write back database.db")
    parser.add_argument("--export-md", type=str, help="Directory path to export all sessions as Markdown")
    parser.add_argument("--dry-run", action="store_true", help="Run migration on backup copy without replacing live DB")
    args = parser.parse_args()
    if args.key is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", args.key.strip()):
        parser.error("--key must contain 64 hexadecimal characters")

    dbs = [args.db] if args.db else detect_platform_dbs()
    keys = [args.key.strip().lower()] if args.key else auto_discover_key()
    active_uids = detect_logged_in_uids()

    print(f"[ENV] OS: {platform.system()} ({platform.release()})")
    print(f"[ENV] Detected Active Local User IDs: {active_uids or 'None found in JSON configs'}")
    print(f"[ENV] Auto-discovered SQLCipher Keys: {len(keys)}")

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
        print("[ERROR] No SQLCipher key available. Specify --key <64-hex>.")
        sys.exit(1)

    src_list = [u.strip() for u in args.source_uids.split(",") if u.strip()] if args.source_uids else None
    skipped = False
    for db in dbs:
        with tempfile.TemporaryDirectory() as temp_dir:
            snapshot = Path(temp_dir) / "database.db"
            copy_database(db, snapshot)
            valid_key = find_database_key(snapshot, keys)
        if valid_key is None:
            print(f"[SKIP] Could not decrypt {db} with provided keys.")
            skipped = True
            continue
        migrate_and_export(
            db_path=db,
            key_hex=valid_key,
            target_uid=args.target_uid.strip(),
            source_uids=src_list,
            export_dir=args.export_md,
            dry_run=args.dry_run,
        )
    if skipped:
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)
