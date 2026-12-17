# Laravel deployment templates

Keep both Laravel deployment guides and wrappers aligned with [the release checks](laravel/LARAVEL_SETUP.MD#dependency-security-required). Install both audit files in the app root and ignore `/.security-audit.log*`.

Run `composer predeploy` before every release. Low, moderate and high findings warn and allow deployment. High findings get a prominent warning. Critical or unrated vulnerabilities, reported malware, incomplete audits and failed checks block deployment. Review the gitignored `.security-audit.log` and run the strict `composer security:check` weekly. Never update dependencies automatically or bypass a failed check.

Run `node --test laravel/security-audit.test.mjs` and `python3 laravel/deployer/test_predeploy.py` here. Use disposable fixtures for wrapper tests. Never deploy to test a template.
