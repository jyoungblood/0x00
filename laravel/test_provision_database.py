"""Offline checks for provision-database.sh. Run with python3 laravel/test_provision_database.py."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().with_name("provision-database.sh")

# Run the actual remote shell command with a fake identity and UAPI executable.
SSH = r'''#!/bin/sh
for command do :; done
printf '%s\n' "$*" >> commands
echo "$command" | sed 's|/usr/local/cpanel/bin/uapi|./uapi|' > remote.sh
id() { echo example; }
. ./remote.sh
'''

UAPI = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
from urllib.parse import unquote

_, output, module, action, *args = sys.argv
assert output == "--output=json" and module == "Mysql"
params = dict(arg.split("=", 1) for arg in args)
for key, value in params.items():
    params[key] = sys.stdin.read() if value == "@/dev/stdin" else unquote(value)
case = os.environ["CASE"]
db = "example_laravel_production"
status, data = 1, None
if action == "list_databases":
    data = [{"database": db if case == "database" else "example_unrelated"}]
elif action == "list_users":
    data = [{"user": "example_deploy"}] if case == "user" else []
    if case == "bad-list":
        data = None
elif action == "create_database":
    assert params == {"name": db}
elif action == "create_user":
    assert "password=@/dev/stdin" in args
    path = ".env.deploy" if params["name"] == "example_deploy" else ".env.production"
    assert len(params["password"]) >= 32 and params["password"] in Path(path).read_text()
    if case == "rejected":
        status, data = 0, params["password"]
        print(data, file=sys.stderr)
elif action in ("set_privileges_on_database", "get_privileges_on_database"):
    assert params["database"] == db
    user = params["user"]
    assert user in ("example_web", "example_deploy")
    grants = ["SELECT", "INSERT", "UPDATE", "DELETE"]
    if user == "example_deploy":
        grants += ["CREATE", "ALTER", "DROP", "INDEX", "REFERENCES"]
    if action == "set_privileges_on_database":
        assert params["privileges"].split(",") == grants
        Path(user).touch()
    else:
        assert Path(user).exists()
        data = sorted(grants) + (["DROP"] if case == "extra" else [])
else:
    sys.exit(1)
print(json.dumps({"result": {"status": status, "data": data}}))
'''


class ProvisionDatabase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = Path(temp.name)
        subprocess.run(["git", "init", "-q"], cwd=self.app, check=True)
        (self.app / "artisan").touch()
        (self.app / ".gitignore").write_text("/.env.production\n/.env.deploy\n")
        (self.app / ".env.example").write_text(
            "APP_DEBUG=true\nAPP_KEY=example\nDB_CONNECTION=sqlite\nDB_URL=local\n"
            "DB_PASSWORD=local\nDEPLOY_DB_PASSWORD=placeholder\nMAIL_MAILER=log\n"
        )
        for name, source in [("ssh", SSH), ("uapi", UAPI)]:
            path = self.app / name
            path.write_text(source)
            path.chmod(0o700)

    def provision(self, case="success", target="example@host", success=False):
        env = dict(os.environ, PATH=f"{self.app}:{os.environ['PATH']}", CASE=case)
        proc = subprocess.run(["bash", SCRIPT, target], cwd=self.app, env=env,
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode == 0, success, proc.stderr)
        log = self.app / "commands"
        return proc.stdout + proc.stderr + (log.read_text() if log.exists() else "")

    def test_provision_and_refuse_rerun(self):
        output = self.provision(success=True)
        self.assertEqual(output.count("Mysql get_privileges_on_database"), 2)
        web, deploy = self.check_files(output)
        self.assertIn("DB_DATABASE=example_laravel_production", web)
        self.assertIn("DB_USERNAME=example_web", web)
        self.assertIn("DEPLOY_DB_USERNAME=example_deploy", deploy)
        self.assertIn("MAIL_MAILER=log", web)
        self.assertIn("APP_DEBUG=false", web)
        self.assertNotIn("DB_URL=", web)
        self.assertNotIn("DEPLOY_DB_", web)
        self.assertIn("Refusing", self.provision())
        self.assertEqual((web, deploy), self.check_files(output))

    def check_files(self, output):
        files = [self.app / name for name in (".env.production", ".env.deploy")]
        for path in files:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        web, deploy = [path.read_text() for path in files]
        for content, other in [(web, deploy), (deploy, web)]:
            password = content.split("DB_PASSWORD=")[1].splitlines()[0]
            self.assertEqual(len(password), 32)
            for pattern in ("[a-z]", "[A-Z]", "[0-9]", "[^a-zA-Z0-9]"):
                self.assertRegex(password, pattern)
            self.assertNotIn(password, output)
            self.assertNotIn(password, other)
        return web, deploy

    def test_remote_preflight(self):
        for case in ["database", "user", "bad-list"]:
            self.assertNotIn("Mysql create_", self.provision(case))
            self.assertFalse((self.app / ".env.production").exists())
            self.assertFalse((self.app / ".env.deploy").exists())

    def test_local_preflight(self):
        for target in ["root@host", "bad;command@host"]:
            self.provision(target=target)
        (self.app / ".gitignore").write_text("!/.env.production\n/.env.deploy\n")
        self.provision()
        self.assertFalse((self.app / "commands").exists())

    def test_bad_grants_abort_before_second_user(self):
        output = self.provision("extra")
        self.assertIn("Unexpected grants", output)
        self.assertEqual(output.count("Mysql create_user"), 1)
        self.check_files(output)

    def test_api_failure_keeps_private_files_and_redacts_passwords(self):
        output = self.provision("rejected")
        self.assertIn("create_user failed", output)
        self.assertNotIn("Mysql set_privileges", output)
        self.check_files(output)


if __name__ == "__main__":
    unittest.main()
