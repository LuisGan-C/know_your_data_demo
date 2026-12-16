"""Create the read-only API user the extraction pipeline connects with (demo Odoo).

Run once (safe to re-run; it updates instead of duplicating):

    python setup_extract_user.py              # group + ACLs + user + API key -> .env
    python setup_extract_user.py --new-key    # rotate the key (old one is deleted)
    python setup_extract_user.py --skip-key   # client Odoo: their admin creates the key in the UI

What it creates (as the Odoo admin from .env):
1. Group "KnowYourData - Extracción (solo lectura)" with READ-ONLY access rights
   (ir.model.access) on exactly the models in config/odoo_models.yaml, and a
   maximum API-key lifetime (Odoo 19 requires an expiry on non-admin keys).
2. Internal user `kyd_extract` (no password, cannot log in to the web UI)
   with that group plus "Internal User" (needed to read cost/margin fields).
3. An API key for that user, generated through `odoo shell` in the Docker
   container: Odoo only lets the first key be created interactively (UI with
   password check) or server-side. The key is written to .env as ODOO_API_KEY.

Caveat (documented in README): "Internal User" itself grants write access to a
few basic models (e.g. contacts). The pipeline cannot use it - its client only
sends read methods - and this script reports exactly which configured models
the user could write.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
import urllib.error
import urllib.request

from common.logging_utils import setup_logging
from common.odoo_client import OdooClient
from common.settings import PROJECT_ROOT, get_env, load_odoo_settings
from extract.config import load_extract_config
from generator.xmlids import XmlIds

log = logging.getLogger("setup_extract_user")

XMLID_MODULE = "kyd_extract"
GROUP_NAME = "KnowYourData - Extracción (solo lectura)"
USER_NAME = "KnowYourData Extracción (API)"
KEY_NAME = "KnowYourData pipeline"
KEY_DAYS = 365
COMPOSE = ["docker", "compose", "--env-file", ".env", "-f", "docker/docker-compose.yml"]

SHELL_SCRIPT = """
import datetime
user = env['res.users'].with_context(active_test=False).search([('login', '=', {login!r})])
assert len(user) == 1, 'user not found'
old = env['res.users.apikeys'].sudo().search([('user_id', '=', user.id), ('name', '=', {name!r})])
old.unlink()
expires = datetime.datetime.now() + datetime.timedelta(days={days}) - datetime.timedelta(hours=1)
key = env['res.users.apikeys'].with_user(user)._generate(None, {name!r}, expires)
env.cr.commit()
print('KYD_OLD_KEYS_DELETED=%d' % len(old))
print('KYD_EXPIRES=%s' % expires.strftime('%Y-%m-%d'))
print('KYD_API_KEY=' + key)
"""


def ensure_group(client: OdooClient, xml: XmlIds) -> int:
    gid = xml.ensure("res.groups", [("group_extract_readonly", {"name": GROUP_NAME})])["group_extract_readonly"]
    client.execute("res.groups", "write", [gid], {"name": GROUP_NAME, "api_key_duration": float(KEY_DAYS)})
    log.info("Group '%s' (id %d), API keys up to %d days.", GROUP_NAME, gid, KEY_DAYS)
    return gid


def ensure_acls(client: OdooClient, xml: XmlIds, gid: int, models: list[str]) -> None:
    """Read-only ir.model.access on the configured models; remove our ACLs on any other model."""
    found = client.search_read("ir.model", [("model", "in", models)], ["model"])
    model_ids = {m["model"]: m["id"] for m in found}
    missing = sorted(set(models) - set(model_ids))
    if missing:
        log.warning("Models not installed, no access right created: %s", ", ".join(missing))
    rows = [
        (f"access_{m.replace('.', '_')}", {"name": f"kyd_extract read {m}", "model_id": mid, "group_id": gid,
                                           "perm_read": True, "perm_write": False, "perm_create": False,
                                           "perm_unlink": False})
        for m, mid in model_ids.items()
    ]  # fmt: skip
    acl_ids = xml.ensure("ir.model.access", rows)
    # Enforce read-only flags even if someone edited them in the UI.
    client.execute("ir.model.access", "write", list(acl_ids.values()),
                   {"group_id": gid, "perm_read": True, "perm_write": False, "perm_create": False,
                    "perm_unlink": False})  # fmt: skip
    stray = client.execute("ir.model.access", "search", [("group_id", "=", gid), ("id", "not in", list(acl_ids.values()))])
    if stray:
        client.execute("ir.model.access", "unlink", stray)
    log.info("Access rights: read-only on %d models%s.", len(acl_ids), f", {len(stray)} stray removed" if stray else "")


def ensure_user(client: OdooClient, gid: int, login: str) -> int:
    base_user = client.search_read("ir.model.data", [("module", "=", "base"), ("name", "=", "group_user")],
                                   ["res_id"])[0]["res_id"]  # fmt: skip
    groups = [(6, 0, [base_user, gid])]
    found = client.execute("res.users", "search", [("login", "=", login)], context={"active_test": False})
    if found:
        uid = found[0]
        client.execute("res.users", "write", [uid], {"group_ids": groups, "active": True})
        log.info("User '%s' exists (id %d); groups reset to Internal User + extraction group.", login, uid)
    else:
        uid = client.execute("res.users", "create", {"name": USER_NAME, "login": login, "group_ids": groups,
                                                      "lang": get_env("ODOO_LANG", "es_MX"),
                                                      "tz": get_env("ODOO_TIMEZONE", "America/Monterrey")})  # fmt: skip
        log.info("User '%s' created (id %d), no password: API access only.", login, uid)
    names = client.execute("res.users", "read", [uid], fields=["all_group_ids"])[0]["all_group_ids"]
    labels = [g["full_name"] if "full_name" in g else g["name"]
              for g in client.execute("res.groups", "read", names, fields=["name"])]  # fmt: skip
    log.info("Effective groups: %s", ", ".join(sorted(labels)))
    return uid


def generate_key(db: str, login: str) -> str:
    script = SHELL_SCRIPT.format(login=login, name=KEY_NAME, days=KEY_DAYS)
    cmd = [*COMPOSE, "exec", "-T", "-e", f"KYD_DB={db}", "odoo", "bash", "-c",
           'odoo shell -d "$KYD_DB" --db_host "$HOST" --db_user "$USER" --db_password "$PASSWORD" '
           "--no-http --log-level=warn"]  # fmt: skip
    log.info("Generating the API key with odoo shell in the container...")
    proc = subprocess.run(cmd, input=script, capture_output=True, text=True, cwd=PROJECT_ROOT, timeout=300)
    out = dict(re.findall(r"^(KYD_\w+)=(.*)$", proc.stdout, flags=re.MULTILINE))
    if proc.returncode != 0 or "KYD_API_KEY" not in out:
        raise RuntimeError(f"odoo shell failed (exit {proc.returncode}):\n{proc.stderr[-2000:]}")
    log.info("API key '%s' created, expires %s (%s old key(s) deleted).", KEY_NAME, out["KYD_EXPIRES"],
             out["KYD_OLD_KEYS_DELETED"])  # fmt: skip
    return out["KYD_API_KEY"].strip()


def write_env(values: dict[str, str]) -> None:
    """Set KEY=value lines in .env (replace if present, else append)."""
    path = PROJECT_ROOT / ".env"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    for key, value in values.items():
        line = f"{key}={value}"
        if re.search(rf"^{key}=.*$", text, flags=re.MULTILINE):
            text = re.sub(rf"^{key}=.*$", lambda _m, line=line: line, text, flags=re.MULTILINE)
        else:
            text = text.rstrip("\n") + f"\n{line}\n"
    path.write_text(text, encoding="utf-8")
    log.info(".env updated: %s", ", ".join(values))


def verify(url: str, db: str, key: str, models: list[str]) -> bool:
    """Call JSON-2 with the new key: reads must work; report any write access."""

    def call(model: str, method: str, body: dict) -> object:
        req = urllib.request.Request(
            f"{url}/json/2/{model}/{method}", data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "X-Odoo-Database": db, "Authorization": f"bearer {key}"},
        )  # fmt: skip
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())

    ok = True
    writable = []
    for m in models:
        try:
            if not call(m, "has_access", {"operation": "read"}):
                log.error("  %s: NOT readable", m)
                ok = False
            if any(call(m, "has_access", {"operation": op}) for op in ("write", "create", "unlink")):
                writable.append(m)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:200]
            if "does not exist" in detail or exc.code == 404:
                continue  # optional model not installed
            log.error("  %s: HTTP %s %s", m, exc.code, detail)
            ok = False
    log.info("JSON-2 check: %s readable.", "all models" if ok else "SOME MODELS NOT")
    if writable:
        log.warning("Write access inherited from 'Internal User' on: %s (the pipeline never writes).",
                    ", ".join(writable))  # fmt: skip
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--new-key", action="store_true", help="generate a new key even if .env has one")
    parser.add_argument("--skip-key", action="store_true", help="do not generate a key (client's admin does it)")
    args = parser.parse_args()
    setup_logging()

    settings = load_odoo_settings()
    login = get_env("ODOO_EXTRACT_USER", "kyd_extract")
    models = [m.model for m in load_extract_config().models]
    client = OdooClient.from_settings(settings, read_only=False)
    xml = XmlIds(client, module=XMLID_MODULE)

    gid = ensure_group(client, xml)
    ensure_acls(client, xml, gid, models)
    ensure_user(client, gid, login)

    key = get_env("ODOO_API_KEY")
    if args.skip_key:
        log.info("Key not generated (--skip-key). Create it in Odoo as '%s' and put it in .env as ODOO_API_KEY.", login)
    elif key and not args.new_key:
        log.info("ODOO_API_KEY already set in .env; keeping it (use --new-key to rotate).")
    else:
        key = generate_key(settings.db, login)
        write_env({"ODOO_EXTRACT_USER": login, "ODOO_API_KEY": key})
    if key:
        return 0 if verify(settings.url, settings.db, key, models) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
