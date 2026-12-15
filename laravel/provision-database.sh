#!/usr/bin/env bash
# Run once from a NEW Laravel application's local Git root, outside deploy.sh.
set -euo pipefail
umask 077

if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: bash provision-database.sh account@host [port=2200]" >&2
    exit 1
fi
[[ -f artisan && -f .env.example && "$(git rev-parse --show-prefix)" == "" ]] || {
    echo "Run from the Laravel Git root with artisan and .env.example." >&2
    exit 1
}
for file in .env.production .env.deploy; do
    if [[ -e "$file" || -L "$file" ]]; then
        echo "Refusing to overwrite $file." >&2
        exit 1
    fi
    if ! git check-ignore -q -- "$file"; then
        echo "Keep $file untracked and add /$file to .gitignore first." >&2
        exit 1
    fi
done

# Keep JSON, passwords and dotenv contents out of shell arguments and traces.
exec python3 - "$1" "${2:-2200}" <<'PYTHON'
import json
from pathlib import Path
import re
import secrets
import string
import subprocess
import sys
from urllib.parse import urlencode

target, port = sys.argv[1:]
if not re.fullmatch(r"[a-z][a-z0-9]{0,15}@[a-zA-Z0-9][a-zA-Z0-9.-]*", target):
    sys.exit("Expected a cPanel account@hostname or account@IPv4 address.")
if not port.isdecimal() or not 1 <= int(port) <= 65535:
    sys.exit("Invalid SSH port.")
account = target.split("@")[0]
if account == "root":
    sys.exit("Use the site's cPanel account.")
database = account + "_laravel_production"
web, deploy = account + "_web", account + "_deploy"
crud = ["SELECT", "INSERT", "UPDATE", "DELETE"]
grants = {web: crud, deploy: crud + ["CREATE", "ALTER", "DROP", "INDEX", "REFERENCES"]}

ssh = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-p", port, target]


def mysql(action, stdin_value=None, **params):
    # cPanel's @file syntax reads raw bytes. Pipe SSH input into /dev/stdin
    # so even a socket-backed SSH session gives uapi a readable pipe.
    command = f'/usr/local/cpanel/bin/uapi --output=json Mysql {action}'
    for key, value in params.items():
        command += " " + urlencode({key: value})
    data = b""
    if stdin_value:
        key, value = stdin_value
        command = f"cat | {command} {key}=@/dev/stdin"
        data = value.encode()
    command = f'test "$(id -un)" = {account} && {command}'
    process = subprocess.run(ssh + [command], input=data, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL if stdin_value else None)
    # Never echo a raw API failure. It can contain input values.
    try:
        result = json.loads(process.stdout)["result"]
        if process.returncode == 0 and result["status"] == 1 and not result.get("errors"):
            return result["data"]
    except (ValueError, TypeError, KeyError):
        pass
    sys.exit(f"Mysql {action} failed on {target}. Check SSH and cPanel UAPI access.")


def check_available(action, field, names):
    rows = mysql(action)
    if not isinstance(rows, list) or not all(
        isinstance(row, dict) and isinstance(row.get(field), str) for row in rows
    ):
        sys.exit(f"Unexpected {action} response. Stopping before creation.")
    for row in rows:
        if row[field].lower() in names:
            sys.exit(f"{row[field]} already exists. Nothing changed.")


def generate_password():
    # Use symbols that are safe in unquoted Laravel dotenv values.
    groups = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "!*+-._?")
    alphabet = "".join(groups)
    while True:
        password = "".join(secrets.choice(alphabet) for _ in range(32))
        if all(set(password).intersection(group) for group in groups):
            return password


check_available("list_databases", "database", [database])
check_available("list_users", "user", grants)

# Start from the example only. A real production environment or APP_KEY
# must never be replaced when provisioning a new account.
passwords = {user: generate_password() for user in grants}
settings = {
    "APP_ENV": "production", "APP_DEBUG": "false", "APP_KEY": "",
    "DB_CONNECTION": "mysql", "DB_HOST": "127.0.0.1", "DB_PORT": "3306",
    "DB_DATABASE": database, "DB_USERNAME": web, "DB_PASSWORD": passwords[web],
}
lines = []
for line in Path(".env.example").read_text().splitlines():
    match = re.match(r"^\s*(?:export\s+)?(\w+)\s*=", line)
    if match and (match[1] in settings or match[1] == "DB_URL" or match[1].startswith("DEPLOY_DB_")):
        continue
    lines.append(line)
lines.extend(f"{key}={value}" for key, value in settings.items())

# Save both passwords before any remote writes, including on partial failure.
with open(".env.production", "x") as production:
    production.write("\n".join(lines) + "\n")
with open(".env.deploy", "x") as migration:
    migration.write(f"DEPLOY_DB_USERNAME={deploy}\nDEPLOY_DB_PASSWORD={passwords[deploy]}\n")

try:
    prefix = {"prefix-size": 16} if len(account) > 8 else {}
    # Exercise the same @file input mode before creating either password.
    mysql("create_database", ("name", database), **prefix)
    for user, privileges in grants.items():
        mysql("create_user", ("password", passwords[user]), name=user, **prefix)
        mysql("set_privileges_on_database", database=database, user=user, privileges=",".join(privileges))
        actual = mysql("get_privileges_on_database", database=database, user=user)
        if not isinstance(actual, list) or sorted(actual) != sorted(privileges):
            sys.exit(f"Unexpected grants for {user} on {database}.")
        print(f"Verified {user} on {database}.")
except BaseException:
    print("Provisioning incomplete. Keep both private files and inspect cPanel before continuing.",
          file=sys.stderr)
    raise
print("Finish .env.production before uploading it as .env. Keep .env.deploy local.")
PYTHON
