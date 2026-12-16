"""Back up / restore the LOCAL demo database (Postgres dump + Odoo filestore).

Usage (from the project root, containers running):
    python backup_demo_db.py backup  [--label loaded-2026-12-08]
    python backup_demo_db.py restore backups/kyd_demo_<label>.dump --yes
    python backup_demo_db.py list

Backups go to backups/ (git-ignored). Restore replaces the database and restarts
the Odoo container, so its cached registry matches the restored data.
Only kyd_* databases are handled.
"""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from common.logging_utils import setup_logging
from common.settings import PROJECT_ROOT, get_env, load_odoo_settings

log = logging.getLogger("backup_demo_db")

BACKUP_DIR = PROJECT_ROOT / "backups"
COMPOSE = ["docker", "compose", "--env-file", str(PROJECT_ROOT / ".env"), "-f",
           str(PROJECT_ROOT / "docker" / "docker-compose.yml")]  # fmt: skip


def _compose(*args: str, stdin=None, stdout=None) -> None:
    cmd = [*COMPOSE, *args]
    log.debug("Running %s", " ".join(cmd))
    subprocess.run(cmd, stdin=stdin, stdout=stdout, check=True)


def backup(db: str, user: str, label: str) -> Path:
    BACKUP_DIR.mkdir(exist_ok=True)
    dump = BACKUP_DIR / f"{db}_{label}.dump"
    filestore = dump.with_suffix(".filestore.tgz")
    log.info("Dumping database '%s' -> %s", db, dump)
    with dump.open("wb") as f:
        _compose("exec", "-T", "db", "pg_dump", "-U", user, "-Fc", db, stdout=f)
    log.info("Archiving filestore -> %s", filestore)
    with filestore.open("wb") as f:
        _compose("exec", "-T", "odoo", "sh", "-c",
                 f"cd /var/lib/odoo/filestore && if [ -d {db} ]; then tar czf - {db}; else tar czf - --files-from /dev/null; fi",
                 stdout=f)  # fmt: skip
    log.info("Backup done: %.1f MB + %.1f MB", dump.stat().st_size / 1e6, filestore.stat().st_size / 1e6)
    return dump


def restore(db: str, user: str, dump: Path) -> None:
    filestore = dump.with_suffix(".filestore.tgz")
    if not dump.exists():
        raise SystemExit(f"Backup not found: {dump}")
    log.info("Stopping Odoo, replacing database '%s' from %s", db, dump)
    _compose("stop", "odoo")
    _compose("exec", "-T", "db", "dropdb", "-U", user, "--if-exists", "--force", db)
    _compose("exec", "-T", "db", "createdb", "-U", user, "-O", user, db)
    with dump.open("rb") as f:
        _compose("exec", "-T", "db", "pg_restore", "-U", user, "-d", db, "--no-owner", stdin=f)
    _compose("start", "odoo")
    if filestore.exists():
        log.info("Restoring filestore from %s", filestore)
        _compose("exec", "-T", "odoo", "sh", "-c", f"rm -rf /var/lib/odoo/filestore/{db}")
        with filestore.open("rb") as f:
            _compose("exec", "-T", "odoo", "sh", "-c",
                     "mkdir -p /var/lib/odoo/filestore && tar xzf - -C /var/lib/odoo/filestore", stdin=f)  # fmt: skip
    _compose("restart", "odoo")
    log.info("Restore done. Odoo restarted; give it a few seconds before connecting.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["backup", "restore", "list"])
    parser.add_argument("file", nargs="?", type=Path, help="dump file to restore")
    parser.add_argument("--label", default=datetime.now().strftime("%Y%m%d-%H%M"))
    parser.add_argument("--yes", action="store_true", help="confirm replacing the database on restore")
    args = parser.parse_args()
    setup_logging()

    db = load_odoo_settings().db
    if not db.startswith("kyd_"):
        log.error("Refusing to handle '%s': only kyd_* databases.", db)
        return 1
    user = get_env("POSTGRES_USER", required=True)

    if args.command == "list":
        for f in sorted(BACKUP_DIR.glob("*.dump")):
            print(f"{f.name:<50} {f.stat().st_size / 1e6:8.1f} MB  {datetime.fromtimestamp(f.stat().st_mtime):%Y-%m-%d %H:%M}")
    elif args.command == "backup":
        backup(db, user, args.label)
    else:
        if not args.file:
            parser.error("restore needs the dump file")
        if not args.yes:
            log.error("Restore REPLACES database '%s'. Re-run with --yes to confirm.", db)
            return 1
        restore(db, user, args.file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
