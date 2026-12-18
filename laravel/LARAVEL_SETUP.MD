# Laravel Setup Guidelines

## System / global environment setup

Install these once on each development machine:

- **[Flock](https://flockphp.com/) (preferred)** — local PHP runtime and web server, with `.test` domains and HTTPS. [Laravel Herd](https://herd.laravel.com/) also works; use one or the other.
- **[DBngin](https://dbngin.com/)** — manage local database servers and versions. Use it for the database services your projects need; avoid running a second instance on the same port through Flock or Herd.
- **[Pun](https://pun.laravel.cloud/)** — PHP formatting, linting and static analysis. A global CLI is convenient; each project must also pin its own development dependency below.

Use the PHP, Composer, Node.js, and npm tools provided by your chosen environment. Match runtime and database versions to each project's requirements.

## Project setup

For each project, link or park it in Flock/Herd, enable local HTTPS, and configure its local database connection in `.env`. Follow the project's README for dependency installation, migrations, frontend assets, and checks.

### MySQL (default)

Use **MySQL for local development and production unless explicitly requested otherwise**. Select MySQL during scaffolding. Before migrating, set `DB_CONNECTION=mysql` in `.env` and `.env.example`, configure `DB_HOST`, `DB_PORT`, `DB_DATABASE`, `DB_USERNAME` and `DB_PASSWORD`, and use `mysql` as the default connection fallback in `config/database.php`. Isolated tests may still use SQLite.

### Pest (default)

Select Pest when scaffolding a Laravel app. Keep `pestphp/pest` and `pestphp/pest-plugin-laravel` in `require-dev`. Configure feature tests in `tests/Pest.php` and keep isolated test environment settings in `phpunit.xml`.

Generate tests with `php artisan make:test --pest ExampleTest`. Run the suite with `php artisan test` or a single file with `vendor/bin/pest tests/Feature/ExampleTest.php`.

### UUIDv7 user IDs (default)

Use UUIDv7 as the actual `users.id`, including user URLs and content relationships. Configure this **before the first migration** on new projects. Laravel 13's built-in [`HasUuids`](https://laravel.com/docs/13.x/eloquent#uuid-and-ulid-keys) generates UUIDv7 and handles string keys/non-incrementing IDs; no extra package, `.env` setting, or auth-provider change is required.

1. **User model:** import `Illuminate\Database\Eloquent\Concerns\HasUuids` in `app/Models/User.php` and add `HasUuids` to its existing traits. Keep the primary-key column named `id`.
2. **Users migration:** replace `$table->id()` with `$table->uuid('id')->primary()`.
3. **Relationships:** use `$table->foreignUuid('user_id')->constrained('users')` for every user reference, including differently named columns such as `managed_by_id`. Preserve indexes and intended delete actions; put `nullable()` before `constrained()` when optional. Related records may keep their own chosen primary-key types.
4. **Framework/package tables:** change `sessions.user_id` to `$table->uuid('user_id')->nullable()->index()`; keep `sessions.id` as its existing session string. If installed, change `passkeys.user_id` and other direct user references to `foreignUuid`. For polymorphic user references, use `uuidMorphs('notifiable')` in database notifications and `uuidMorphs('tokenable')` in Sanctum personal access tokens; use `nullableUuidMorphs` where nullable. Ensure every model sharing that polymorphic column has a compatible key type. Edit application/published migrations, never vendor files.
5. **Routes and application types:** use `whereUuid()` instead of `whereNumber()` for user parameters and `uuid` instead of `integer` validation. Use `string`/`?string` for user IDs in PHP, Livewire properties, services, broadcast-channel callbacks and PHPDoc, plus `string` in TypeScript. Remove numeric casts. Normal route model binding, `exists` checks and Eloquent relationships still use `id`; retain authorization checks.
6. **Factories, imports and tests:** let Eloquent generate IDs; raw query-builder inserts must supply `(string) Str::uuid7()` (`Illuminate\Support\Str`). Replace numeric user fixtures. Verify new IDs with `Str::isUuid($user->id, 7)` and test login/remember-me, password reset, email confirmation, admin editing and ownership restrictions; include installed token/passkey/notification flows.

**Existing databases:** add a new migration, back up and rehearse on a copy. Map each old ID to one UUIDv7 and update every reference, including import mappings and ID-derived keys. Preserve credentials and existing passkey user handles; handle queued payloads and revoke sessions containing old IDs. Verify row counts, relationships and unchanged content, then coordinate the schema/code switch in maintenance mode. Do not rewrite already-deployed migrations or reset populated databases.

**Full SQL replacement:** when intentionally importing a complete converted snapshot, drop all included application tables before recreating any, with foreign-key checks disabled for that import connection, then restore checks. A per-table drop/create dump can collide with old numeric foreign-key types even with checks disabled. Back up first, keep the database itself and server `.env`/APP_KEY, test the import, and reopen only with matching code.

### Pun and release checks (required)

Install the tested version as a development dependency so every developer uses the same executable:

```bash
composer require --dev shipfastlabs/pun:0.4.3
vendor/bin/pun --version
```

The first project-local run downloads the matching native binary and verifies its checksum; with a signed-in GitHub CLI it also verifies the build attestation. Production uses `composer install --no-dev` and does not need Pun.

1. For an existing Pint project, run `vendor/bin/pun migrate --from pint --dry-run`, review its output, then run it without `--dry-run`. For a new project, use `vendor/bin/pun init`. Commit `pun.toml` and both Composer files.
2. Set `[php] version` to the production PHP target. Preserve the project's formatting conventions and select its Laravel/test extensions. Use `[files] paths = ["."]` and exclude reference/generated directories as appropriate. Do not explicitly exclude `vendor`: Pun already skips dependency diagnostics, and a global exclusion prevents its analyser from discovering dependency symbols.
3. Keep PHPStan/Larastan installed and preserve `composer types:check` and `phpstan.neon`. Pun's analysis is supplementary while its framework coverage is incomplete. Match its analysis paths to the existing PHPStan paths; the current projects use `preset = "phpstan/level_7"`.
4. Review the first full `vendor/bin/pun check`. Existing analysis findings may be baselined only with the user's approval: generate `pun-baseline.toml`, set `[analyse] baseline = "pun-baseline.toml"`, and commit it. A baseline records accepted initial debt, not proven false positives. New findings must be fixed; do not automatically regenerate the baseline.
5. Copy [security-audit.mjs](security-audit.mjs) and [security-audit.test.mjs](security-audit.test.mjs) into the application root. Commit both and add `/.security-audit.log*` to the application’s `.gitignore`. Configure the Composer scripts below. Keep the project's existing tests, frontend checks and build in its release gate. Run `composer predeploy` before any deployment.
6. Add `shipfastlabs/pun` to the `packages` array in `boost.json`, preserving existing entries. Add `pint/core` to `config/boost.php`'s excluded guidelines. Use `.ai/guidelines/shipfastlabs/pun/core.md` to override Pun's bundled guidance: require the project-local binary, retain Larastan and Composer, review fixes locally, and require the release gate. Run `composer boost:update` and verify that `AGENTS.md` and the selected agents' `pun-development` skills are refreshed.

Use these script names consistently:

```json
{
    "lint": ["pun check --fix"],
    "lint:check": ["pun check"],
    "security:check": ["node security-audit.mjs strict"],
    "predeploy": [
        "Composer\\Config::disableProcessTimeout",
        "@composer validate --no-check-publish",
        "@composer install --no-interaction --prefer-dist",
        "npm ci --no-audit",
        "node --test security-audit.test.mjs",
        "node security-audit.mjs deploy",
        "@ci:check",
        "npm run build",
        "head -n 1 .security-audit.log"
    ]
}
```

Merge this example into the existing scripts; do not replace them wholesale. `ci:check` must include `lint:check`, `types:check`, the PHP suite and all relevant frontend checks/tests. Add missing frontend checks to `predeploy`, and omit the extra build if `ci:check` already builds. Both package managers must install from committed lockfiles. Dependency updates remain deliberate, reviewed work using Composer/npm.

During development, run `vendor/bin/pun check --dirty` after PHP edits. Apply and review fixes with `vendor/bin/pun check --fix --dirty`. Full release checks are read-only for source code; never run automatic fixes on production.

### Dependency security (required)

`composer predeploy` checks both lockfiles, including development and indirect dependencies. Low, moderate and high findings warn and allow deployment. High findings get a prominent warning. Critical or unrated vulnerabilities, reported malware, incomplete audits and failed checks block deployment. Abandoned packages warn. Composer policy matches also block the release.

The final summary points to `.security-audit.log` in the project root. Each complete scan replaces this private, gitignored report. A failed scan leaves the last complete report in place. Run `composer security:check` weekly for strict review of both audits. It fails on any finding. Review high findings first, make targeted updates separately and rerun the checks. No command applies fixes automatically.

Use Composer 2.11 and npm with audit report v2. The separate npm audit replaces the duplicate install-time scan. Run `node --test security-audit.test.mjs` for offline policy tests. Keep the same release policy in `.ai/guidelines/shipfastlabs/pun/core.md` and in generated agent instructions.

The [basic deployment script](deploy.sh) and [Deployer wrapper](deployer/deploy.sh) call `composer predeploy` locally before pushing or contacting production. Prepared-release activation reruns the gate and verifies that the prepared commit matches the locally checked commit. Tests must use isolated test databases and fake external services.


### Laravel Brain (optional)

Recommend [Laravel Brain](https://github.com/laramint/laravel-brain) for exploring the app's architecture. If wanted:

- Install: `composer require --dev laramint/laravel-brain`.
- Set `LARAVEL_BRAIN_AUTO_DISCOVER_ROUTES=true` in the local `.env`.
- Run `php artisan brain:scan`. Auto-discovery also applies to the viewer's **Re-scan** button.
- Recommend connecting Brain's MCP server in Codex and Claude Code: `php artisan mcp:start brain`. Install `laravel/mcp` as a dev dependency if missing.

### Cloudflare trusted proxies

For sites behind Cloudflare, configure [trusted proxies](https://laravel.com/docs/requests#configuring-trusted-proxies) so `$request->ip()` resolves the visitor IP for rate limiting, logging, and IP-based logic.

In `bootstrap/app.php`, import `Illuminate\Http\Request`. Add this first inside the existing `withMiddleware` callback:

```php
$middleware->trustProxies(at: '*', headers: Request::HEADER_X_FORWARDED_FOR);
```

Use `'*'` only when the origin accepts traffic exclusively through Cloudflare. If directly accessible, pass an array of [Cloudflare's published IPv4 and IPv6 ranges](https://www.cloudflare.com/ips/) to `at` instead, and keep it current.
