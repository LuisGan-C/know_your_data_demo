"""Drop the LOCAL demo database so it can be rebuilt from scratch.

Usage (from the project root):
    python reset_demo_db.py --yes
    python bootstrap_odoo.py
    python run_generator.py master

Only databases named kyd_* can be dropped. Requires ODOO_MASTER_PASSWORD.
"""

from __future__ import annotations

import argparse
import logging
import sys

from common.logging_utils import setup_logging
from common.odoo_client import server_proxy
from common.settings import get_env, load_odoo_settings

log = logging.getLogger("reset_demo_db")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true", help="confirm dropping the database")
    args = parser.parse_args()
    setup_logging()

    settings = load_odoo_settings()
    if not settings.db.startswith("kyd_"):
        log.error("Refusing to drop '%s': only kyd_* databases can be reset.", settings.db)
        return 1
    if not args.yes:
        log.error("This DROPS database '%s' at %s. Re-run with --yes to confirm.", settings.db, settings.url)
        return 1

    db = server_proxy(f"{settings.url}/xmlrpc/2/db", timeout=600)
    if not db.db_exist(settings.db):
        log.info("Database '%s' does not exist; nothing to do.", settings.db)
        return 0
    db.drop(get_env("ODOO_MASTER_PASSWORD", required=True), settings.db)
    log.info("Dropped database '%s'.", settings.db)
    return 0


if __name__ == "__main__":
    sys.exit(main())
