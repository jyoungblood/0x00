"""Offline deployment gate regression tests; no real Git push, SSH or install.

Usage: python3 test_predeploy.py [path/to/deploy.sh] [branch]
"""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


WRAPPER = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).with_name("deploy.sh")
BRANCH = sys.argv[2] if len(sys.argv) > 2 else "main"
REVISION = "a" * 40

FAKE_TOOL = r'''
import json, os, sys
from pathlib import Path

name = Path(sys.argv[0]).name
args = sys.argv[1:]
with open("commands.jsonl", "a") as log:
    log.write(json.dumps([name, *args]) + "\n")
if name == "composer" and args == ["predeploy"]:
    status = int(os.environ.get("GATE_EXIT", "0"))
    if status == 0:
        Path("public/build/assets").mkdir(parents=True)
        Path("public/build/manifest.json").write_text("{}")
        Path(".security-audit.log").write_text("Security WARNING HIGH\nprivate details\n")
        Path("gate-complete").touch()
    sys.exit(status)
if name == "git":
    if args == ["branch", "--show-current"]:
        print(os.environ["TEST_BRANCH"])
    elif args == ["status", "--porcelain"]:
        if os.environ.get("DIRTY") == "1" or (
            os.environ.get("CHANGE_DURING_CHECK") == "1" and Path("gate-complete").exists()
        ):
            print(" M app/Example.php")
    elif args == ["rev-parse", "HEAD"]:
        print(os.environ["TEST_REVISION"])
    elif args[:1] == ["push"]:
        pass
    elif args[:1] == ["archive"]:
        output = next(a.removeprefix("--output=") for a in args if a.startswith("--output="))
        Path(output).write_bytes(b"test artifact")
    else:
        sys.exit("Unexpected git command: " + repr(args))
elif name == "php":
    if args[:1] == ["-r"]:
        print("b" * 32)
    elif args[:1] not in (["deploy/read-credentials.php"], ["vendor/bin/dep"]):
        sys.exit("Unexpected PHP command: " + repr(args))
else:
    sys.exit("Unexpected command: " + name)
'''

PREPARED_HARNESS = r'''<?php
namespace Deployer;

$tasks = [];
$calls = [];
function set(...$args) {}
function desc(...$args) {}
function fail(...$args) {}
function task($name, $body) { $GLOBALS['tasks'][$name] = $body; }
function get($name, $default = null) {
    if ($name !== 'restart_litespeed_php') { throw new \LogicException($name); }
    return $GLOBALS['argv'][3] === 'default' ? $default : $GLOBALS['argv'][3] === 'enabled';
}
function info($message) {}
function input() {
    return new class {
        function getOption($name) { return $GLOBALS['argv'][2]; }
    };
}
function run($command) {
    $GLOBALS['calls'][] = $command;
    return str_starts_with($command, 'cat ') ? $GLOBALS['argv'][3] : '';
}
function test($command) {
    if ($command === '[ -x /usr/local/lsws/bin/lshttpd ]') {
        return $GLOBALS['argv'][4] === 'installed';
    }
    if ($command !== '[ -f {{current_path}}/.deployment-maintenance ]') {
        throw new \LogicException('Unexpected check: '.$command);
    }
    return $GLOBALS['argv'][3] === 'marked';
}
require $argv[1];
if ($argv[2] === 'litespeed') {
    $tasks['release:litespeed']();
    echo json_encode($calls);
    exit;
}
if ($argv[2] === 'maintenance') {
    $tasks['release:reopen']();
    echo json_encode(['calls' => $calls, 'steps' => array_filter($tasks, 'is_array')]);
    exit;
}
try {
    $tasks['release:require_prepared']();
    echo json_encode(['passed' => true, 'calls' => $calls]);
} catch (\RuntimeException $e) {
    echo json_encode(['passed' => false, 'calls' => $calls, 'message' => $e->getMessage()]);
}
'''


class DeploymentGateTests(unittest.TestCase):
    def run_wrapper(self, mode=(), **settings):
        with tempfile.TemporaryDirectory(prefix="deploy-gate-") as directory:
            root = Path(directory)
            shutil.copyfile(WRAPPER, root / "deploy.sh")
            (root / "vendor/bin").mkdir(parents=True)
            (root / "vendor/bin/dep").touch()
            (root / "bin").mkdir()
            for name in ("git", "php", "composer"):
                executable = root / "bin" / name
                executable.write_text("#!" + sys.executable + "\n" + FAKE_TOOL)
                executable.chmod(0o755)
            env = {
                "PATH": str(root / "bin") + ":/usr/bin:/bin",
                "TMPDIR": str(root),
                "TEST_BRANCH": BRANCH,
                "TEST_REVISION": REVISION,
                **settings,
            }
            result = subprocess.run(
                ["/bin/bash", "deploy.sh", *mode], cwd=root, env=env,
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15,
            )
            log = root / "commands.jsonl"
            commands = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
            return result, commands

    def test_failed_check_or_audit_service_stops_every_release_mode(self):
        for mode in ((), ("--prepare",), ("--activate",)):
            for status in ("1", "2"):
                with self.subTest(mode=mode, status=status):
                    result, commands = self.run_wrapper(mode, GATE_EXIT=status)
                    self.assertEqual(result.returncode, int(status), result.stderr)
                    self.assertIn(["composer", "predeploy"], commands)
                    self.assertFalse(any(c[0] == "php" or c[:2] == ["git", "push"] for c in commands))

    def test_passing_checks_precede_push_and_deployment(self):
        for mode, task in (((), "deploy"), (("--prepare",), "release:prepare"), (("--activate",), "release:activate")):
            with self.subTest(mode=mode):
                result, commands = self.run_wrapper(mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines()[-1], "Security WARNING HIGH")
                self.assertNotIn("private details", result.stdout)
                gate = commands.index(["composer", "predeploy"])
                deploy = ["php", "vendor/bin/dep", task, "production", "--revision=" + REVISION]
                self.assertGreater(commands.index(deploy), gate)
                pushes = [i for i, c in enumerate(commands) if c[:2] == ["git", "push"]]
                self.assertEqual(len(pushes), 0 if mode == ("--activate",) else 1)
                self.assertTrue(all(i > gate for i in pushes))

    def test_source_changed_during_checks_cannot_be_deployed(self):
        result, commands = self.run_wrapper(CHANGE_DURING_CHECK="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Tracked source changed", result.stderr)
        self.assertFalse(any(c[0] == "php" or c[:2] == ["git", "push"] for c in commands))

    def test_dirty_prepared_activation_stops_before_checks(self):
        result, commands = self.run_wrapper(("--activate",), DIRTY="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("clean checkout", result.stderr)
        self.assertNotIn(["composer", "predeploy"], commands)

    def test_litespeed_refresh_requires_opt_in_and_installed_server(self):
        recipe = WRAPPER.parent / "deploy/laravel.php"
        with tempfile.TemporaryDirectory(prefix="litespeed-gate-") as directory:
            harness = Path(directory) / "litespeed.php"
            harness.write_text(PREPARED_HARNESS)
            for setting, server in (("default", "installed"), ("disabled", "installed"),
                                    ("enabled", "absent"), ("enabled", "installed")):
                with self.subTest(setting=setting, server=server):
                    result = subprocess.run(
                        ["php", str(harness), str(recipe), "litespeed", setting, server],
                        capture_output=True, text=True, timeout=15,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    calls = json.loads(result.stdout)
                    if setting == "enabled" and server == "installed":
                        command, = calls
                        self.assertIn('touch "$HOME/.lsphp_restart.txt"', command)
                    else:
                        self.assertEqual(calls, [])

    def test_only_marked_releases_reopen_after_switch_before_health_checks(self):
        recipe = WRAPPER.parent / "deploy/laravel.php"
        with tempfile.TemporaryDirectory(prefix="maintenance-gate-") as directory:
            harness = Path(directory) / "maintenance.php"
            harness.write_text(PREPARED_HARNESS)
            for marker in ("absent", "marked"):
                with self.subTest(marker=marker):
                    result = subprocess.run(
                        ["php", str(harness), str(recipe), "maintenance", marker],
                        capture_output=True, text=True, timeout=15,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    report = json.loads(result.stdout)
                    steps = report["steps"]
                    for task in ("release:build", "release:prepare"):
                        self.assertNotIn("release:migrate", steps[task])
                        self.assertNotIn("release:reopen", steps[task])
                        self.assertNotIn("release:litespeed", steps[task])
                    for task in ("deploy", "release:activate"):
                        order = ["release:migrate", "deploy:symlink", "release:litespeed", "release:reopen", "release:health"]
                        self.assertEqual([step for step in steps[task] if step in order], order)
                    if marker == "absent":
                        self.assertEqual(report["calls"], [])
                    else:
                        command, = report["calls"]
                        self.assertLess(command.index("sha256sum --check"), command.index("artisan up"))

    def test_prepared_release_must_match_checked_revision(self):
        php = shutil.which("php")
        self.assertIsNotNone(php, "PHP is required to test the prepared-release guard")
        recipe = WRAPPER.parent / "deploy/laravel.php"
        with tempfile.TemporaryDirectory(prefix="prepared-gate-") as directory:
            harness = Path(directory) / "prepared.php"
            harness.write_text(PREPARED_HARNESS)
            for expected, prepared, passes in ((REVISION, REVISION, True), (REVISION, "c" * 40, False), ("", REVISION, False)):
                with self.subTest(expected=expected, prepared=prepared):
                    result = subprocess.run(
                        [php, str(harness), str(recipe), expected, prepared],
                        capture_output=True, text=True, timeout=15,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    report = json.loads(result.stdout)
                    self.assertEqual(report["passed"], passes)
                    if not passes:
                        self.assertFalse(any(".prepared" in c for c in report["calls"]))


HEALTH_HARNESS = r'''<?php
namespace Deployer\Exception {
    class RunException extends \RuntimeException {
        public function getExitCode(): int { return $this->getCode(); }
    }
}
namespace Deployer {
    $tasks = $calls = $warnings = $sleeps = $attempts = [];
    $scenario = json_decode($argv[2], true, flags: JSON_THROW_ON_ERROR);
    function set(...$args) {}
    function desc(...$args) {}
    function fail(...$args) {}
    function task($name, $body) { $GLOBALS['tasks'][$name] = $body; }
    function get($name) {
        if ($name !== 'public_url') { throw new \LogicException('Unexpected setting: '.$name); }
        return 'https://example.test';
    }
    function quote($value) { return escapeshellarg($value); }
    function warning($message) { $GLOBALS['warnings'][] = $message; }
    function sleep($seconds) { $GLOBALS['sleeps'][] = $seconds; }
    function run($command) {
        $GLOBALS['calls'][] = $command;
        if ($command === 'cat {{current_path}}/REVISION') { return str_repeat('a', 40); }
        if ($command === 'cat {{current_path}}/public/build/manifest.json') {
            return '{"app":{"isEntry":true,"file":"assets/app.js","css":["assets/app.css"]}}';
        }
        if (preg_match('~/deploy-revision\.(txt|php)\?~', $command, $match)) {
            $extension = $match[1];
            $attempt = $GLOBALS['attempts'][$extension] ?? 0;
            $GLOBALS['attempts'][$extension] = $attempt + 1;
            $responses = $GLOBALS['scenario'][$extension] ?? [['body' => str_repeat('a', 40)]];
            $response = $responses[min($attempt, count($responses) - 1)];
            if (isset($response['exit'])) {
                throw new \Deployer\Exception\RunException('Request failed', $response['exit']);
            }
            $status = $response['status'] ?? 200;
            if (str_contains($command, '--fail') && $status >= 400) {
                throw new \Deployer\Exception\RunException('HTTP failure', 22);
            }
            return ($response['body'] ?? '').(str_contains($command, '--write-out') ? "\n".$status : '');
        }
        if (preg_match('~/(up\?|build/assets/app\.(js|css))~', $command)) {
            if (str_contains($command, $GLOBALS['scenario']['fail_path'] ?? 'NEVER_MATCH')) {
                throw new \Deployer\Exception\RunException('Application health or asset failed', 22);
            }
            return '';
        }
        throw new \LogicException('Unexpected command: '.$command);
    }
    require $argv[1];
    try {
        $tasks['release:health']();
        $passed = true;
        $message = '';
    } catch (\RuntimeException $exception) {
        $passed = false;
        $message = $exception->getMessage();
    }
    echo json_encode(compact('passed', 'message', 'calls', 'warnings', 'sleeps', 'attempts'));
}
'''


class ReleaseHealthTests(unittest.TestCase):
    def run_health(self, **scenario):
        with tempfile.TemporaryDirectory(prefix="release-health-") as directory:
            harness = Path(directory) / "health.php"
            harness.write_text(HEALTH_HARNESS)
            result = subprocess.run(
                ["php", str(harness), str(WRAPPER.parent / "deploy/laravel.php"), json.dumps(scenario)],
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_matching_revisions_continue_to_health_and_assets_without_delay(self):
        report = self.run_health()
        self.assertTrue(report["passed"], report["message"])
        self.assertEqual(report["attempts"], {"txt": 1, "php": 1})
        self.assertEqual(report["sleeps"], [])
        for path in ("/up?", "/build/assets/app.js", "/build/assets/app.css"):
            self.assertTrue(any(path in call for call in report["calls"]), path)

    def test_stale_static_and_php_revisions_retry_independently_then_pass(self):
        responses = [{"body": "b" * 40}, {"body": REVISION}]
        report = self.run_health(txt=responses, php=responses)
        self.assertTrue(report["passed"], report["message"])
        self.assertEqual(report["attempts"], {"txt": 2, "php": 2})
        self.assertEqual(report["sleeps"], [2, 2])
        self.assertEqual(len(report["warnings"]), 2)
        probes = [call for call in report["calls"] if "/deploy-revision." in call]
        self.assertEqual(len(set(probes)), 4, "Every probe must use a fresh cache key")

    def test_persistent_mismatch_reports_endpoint_expected_actual_and_published_state(self):
        for extension in ("txt", "php"):
            with self.subTest(extension=extension):
                report = self.run_health(**{extension: [{"body": "b" * 40}]})
                self.assertFalse(report["passed"])
                self.assertEqual(report["attempts"][extension], 5)
                self.assertEqual(report["sleeps"], [2] * 4)
                for detail in ("deploy-revision." + extension, REVISION, "b" * 40, "HTTP 200", "5 attempts", "no automatic rollback"):
                    self.assertIn(detail, report["message"])
                self.assertFalse(any("/up?" in call for call in report["calls"]))

    def test_http_errors_and_transport_failures_can_recover(self):
        report = self.run_health(php=[{"status": 503}, {"exit": 28}, {"body": REVISION}])
        self.assertTrue(report["passed"], report["message"])
        self.assertEqual(report["attempts"]["php"], 3)
        self.assertEqual(report["sleeps"], [2, 2])

    def test_non_revision_http_and_transport_failures_remain_failures(self):
        scenarios = [
            ({"status": 302, "body": REVISION}, "HTTP 302"),
            ({"status": 503, "body": REVISION}, "HTTP 503"),
            ({"body": "<html>" + "x" * 1000}, "non-revision response"),
            ({"body": ""}, "empty response"),
            ({"exit": 28}, "exit code 28"),
        ]
        for response, detail in scenarios:
            with self.subTest(detail=detail):
                report = self.run_health(php=[response])
                self.assertFalse(report["passed"])
                self.assertEqual(report["attempts"]["php"], 5)
                self.assertIn(detail, report["message"])
                self.assertLess(len(report["message"]), 600)
                self.assertNotIn("<html>", report["message"])

    def test_health_and_asset_failures_still_fail_after_revisions_match(self):
        for path in ("/up?", "/build/assets/app.js", "/build/assets/app.css"):
            with self.subTest(path=path):
                report = self.run_health(fail_path=path)
                self.assertFalse(report["passed"])
                self.assertIn("Application health or asset failed", report["message"])


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=2)
