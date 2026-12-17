# Zero-downtime Laravel deployment

Use Deployer 8 with release directories and one atomic `current` symlink.
Daily deployment is one command:

```bash
./deploy.sh
```

This guide targets Laravel sites on Linux VPS accounts with Apache/PHP-FPM, MySQL and SSH access.
The examples use AlmaLinux, WHM/cPanel and EasyApache PHP paths. Adapt the paths and versions to the server.
Before relying on zero-downtime deployment, check public health, assets and PHP revision responses during a release switch.
For apps with background tasks, also check worker restarts and scheduler execution.
The first conversion from an old web directory can briefly interrupt requests. Later releases switch `current` atomically. A migration that breaks compatibility with live code can still require [brief maintenance](#maintenance-for-incompatible-migrations).

## Copy the recipe

Copy [security-audit.mjs](security-audit.mjs) and [security-audit.test.mjs](security-audit.test.mjs) alongside the wrapper in the application root. Low, moderate and high findings warn and allow deployment. High findings get a prominent warning. Critical or unrated vulnerabilities, reported malware, incomplete audits and failed checks block deployment.

**Copy the canonical [deployer/](deployer/) recipe verbatim into the Laravel project. Only modify site-specific configuration. Obtain explicit user approval before deviating from the recipe.**

Use this directory as the source of truth, even when another project is available as a reference. Set host, paths, PHP, URL, database and service options in `deploy.php`. For another release branch, change the branch in `deploy.php` and the branch check, message and push target in `deploy.sh`. Keep the interactive commit, exact-revision push, local credential reader, Deployer tasks and checks intact. If the host or project tooling conflicts with the recipe, explain the conflict and ask before replacing or editing shared behavior.

Merge [public.htaccess.example](deployer/public.htaccess.example) with the application's `public/.htaccess`.
The added rules enforce HTTPS and block HTTP access to PHP INI files.

Install the tested Deployer version:

```bash
composer require --dev deployer/deployer:8.0.5
chmod +x deploy.sh
```

Edit `deploy.php` for the site:

| Setting | Example |
| --- | --- |
| Host / SSH account / port | `203.0.113.10` / `example` / `2200` |
| Deployment directory | `/home/example/app` |
| Public directory | `/home/example/public_html` |
| PHP executable | `/opt/cpanel/ea-php83/root/usr/bin/php` |
| Composer executable | `/home/example/bin/composer` |
| Public URL | `https://example.com` |
| Expected database | `example_laravel_production` |
| Queue worker | `false` for sites without a worker |

This recipe expects Laravel, MySQL, Vite, `npm ci`, `npm run build`, a `main` branch and an `origin` remote.
Complete the [required Pun and release-check setup](LARAVEL_SETUP.MD#pun-and-release-checks-required). The wrapper requires `composer predeploy`, including isolated tests and both dependency audits, and runs it locally before any push or production access.
It runs pending Laravel migrations. It is not a generic plain-PHP or no-frontend recipe.
The server receives a built archive. It needs neither Node nor a GitHub SSH key.

Add these entries to `.gitignore`:

```gitignore
/.security-audit.log*
/.env.production
/.env.deploy
/public/build/
```

Check `git ls-files public/build` too: adding an ignore rule does not untrack existing files.
If it lists generated assets, run `git rm --cached -r public/build` and commit that change; local files stay in place.
The deploy wrapper uploads the fresh build separately from the source archive.

## Required verification for agents

Before the first deployment or any recipe upgrade, run these checks from the 0x00 repository. Set `app` to the absolute project path and `branch` to the release branch.

```bash
app=/absolute/path/to/project
branch=main
recipe=laravel/deployer
diff -ru "$recipe/deploy" "$app/deploy"
cmp laravel/security-audit.mjs "$app/security-audit.mjs"
cmp laravel/security-audit.test.mjs "$app/security-audit.test.mjs"
(cd "$app" && node --test security-audit.test.mjs && git check-ignore .security-audit.log)
cmp "$recipe/test_predeploy.py" "$app/test_predeploy.py"
cmp "$recipe/public.htaccess.example" "$app/public.htaccess.example"
diff -u "$recipe/deploy.sh" "$app/deploy.sh"
diff -u "$recipe/deploy.php" "$app/deploy.php"
diff -u "$recipe/public.htaccess.example" "$app/public/.htaccess"
python3 "$recipe/test_predeploy.py" "$app/deploy.sh" "$branch"
(cd "$app" && composer show deployer/deployer && php vendor/bin/dep tree deploy)
```

- Require identical shared files. Review each diff by hand. Only the listed branch substitutions, site settings and merged application rewrite rules should differ. Confirm the pinned Deployer version, executable wrapper, HTTPS enforcement and PHP INI protections. Resolve unexpected differences before deployment.
- Verify Git ignores `.env.deploy`, `.env.production` and `public/build`. Check that none are tracked or in the release archive. Run `php deploy/read-credentials.php` locally from the application directory. Never print credential values.
- Run the full release gate before production access. For an existing live site, record the current release and check for pending migrations. Verify that preparation leaves the live release unchanged and that activation uses the checked commit. Monitor public requests during the switch.
- Before reporting completion, verify the remote branch, `current/REVISION`, and both public revision markers match the checked commit. Verify health, entry assets, shared paths, restricted web database user and absence of migration credential files on the server. Report comparisons, test results, approved exceptions and any checks that could not run.

## Prepare the hosting account

Set up SSH keys and the expected host key on the deployment machine.
Run the account bootstrap:

```bash
ssh -p 2200 example@203.0.113.10 'bash -s' < deploy/setup-server.sh
```

The script checks and installs Composer, then creates private release directories.
It retains existing Composer and directories. It does not change the database or web routing.
Optional arguments select another PHP executable and app directory.
Composer uses a command-specific `allow_url_fopen=1` setting.

The script also checks systemd lingering. Basic sites without background workers can ignore that result.

## Use separate database users

For a **new site**, run the shared [provision-database.sh](provision-database.sh) once from the local Laravel Git root. Use Python 3, the SSH keys and verified host key from account setup, and a cPanel account with [UAPI](https://api.docs.cpanel.net/cpanel/introduction) access. Check the [Git ignore rules](#copy-the-recipe) first. Adjust the path to your 0x00 checkout.

```bash
bash ../0x00/laravel/provision-database.sh example@203.0.113.10 2200
```

This creates `example_laravel_production` and verifies the grants below on that database only. Match `expected_database` in `deploy.php` to the generated name. Create `example_laravel_local` separately for local development.

| User | Privileges |
| --- | --- |
| `example_web` | SELECT, INSERT, UPDATE, DELETE |
| `example_deploy` | SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES |

The script generates a separate random 32-character password for each user with uppercase and lowercase letters, digits and symbols. It creates two local files with mode `600`.

- `.env.production` starts from `.env.example` with the web login, MySQL on `127.0.0.1:3306`, production mode, debug off and an empty `APP_KEY`. Finish it below.
- `.env.deploy` contains `DEPLOY_DB_USERNAME` and `DEPLOY_DB_PASSWORD`. Keep it local for future migrations. An alternative runner can use `DEPLOY_CREDENTIALS_FILE` to select another private dotenv file.

Leave the script in 0x00. It stays outside the release archive and leaves no script on the server.

**Existing site or interrupted setup?** The script refuses existing files, databases or users. After a partial failure, keep the private files and inspect cPanel. Complete only missing steps using the grants above. For an existing installation, preserve its web credentials and `APP_KEY` and use [credentials.env.example](deployer/deploy/credentials.env.example) to configure a private local `.env.deploy` if needed.

Deployer passes migration credentials through SSH stdin and hides the payload in deployment logs.
The migration process overrides its database credentials in memory. The web configuration cache retains the restricted user.
The helper rejects database URLs and separate read/write connections. Those configurations need an adapted helper.
This separation limits routine web privileges. It does not isolate credentials from a compromised server during deployment.

## Configure the production environment

Edit the generated `.env.production` locally. Check `APP_ENV=production`, `APP_DEBUG=false`, the HTTPS URL, database details and integration credentials.
For a new app with an empty `APP_KEY` in this file, run `php artisan key:generate --env=production --force` locally. Preserve an existing key.
For database-backed workers, use the shared database cache for restart signals.

Upload the environment once:

```bash
ssh -p 2200 example@203.0.113.10 'umask 077; set -C; cat > /home/example/app/shared/.env' < .env.production
```

**`set -C` refuses to overwrite an existing file.**

### Update environment variables after launch

Edit the local `.env.production`. From the local project directory, run:

```bash
scp -P 2200 .env.production example@203.0.113.10:/home/example/app/shared/.env
./deploy.sh
```

Replace the example account, host, port and path with the site values.
`scp` uses uppercase `-P` for the SSH port and overwrites the entire destination file.
Keep `.env.production` complete and current before upload. Preserve the production `APP_KEY`.
The initial setup creates the server file with private permissions (0600).

Laravel caches environment values. Uploading the file alone does not refresh the active release.
Deployment rebuilds the configuration cache and signals enabled queue workers to restart.
`./deploy.sh` does not upload `.env.production` automatically.

If you edit `/home/example/app/shared/.env` directly on the server, run `./deploy.sh` afterward.
Keep the local environment and server environment consistent.

## Configure Apache and PHP-FPM once

Enable **PHP-FPM** for the domain. Do not use the inherited **FastCGI** handler, which is our servers' system default.
**OPcache is recommended** for web requests. Our machines already have it enabled.

The tested layout keeps the existing primary-domain document root:

```text
/home/example/public_html -> /home/example/app/current/public
/home/example/app/current -> releases/005
/home/example/app/releases/005/
/home/example/app/shared/
    .env
    storage/
    build-assets/
    public/.user.ini
    public/php.ini
    public/.well-known/
```

Check both HTTP and HTTPS virtual hosts before the first launch.
Apache must allow the symlinks. Symlinks and targets must belong to the site account.
PHP-FPM must run as that account and allow access to the private app directory.
If the pool uses `open_basedir`, its allowed paths must include the private app directory.
`open_basedir` disables PHP's realpath cache. Check cache behavior for the actual pool configuration before launch.

In cPanel, open **MultiPHP INI Editor → Editor Mode → the domain**.
Retain existing settings and add:

```ini
opcache.validate_timestamps = 1
opcache.revalidate_freq = 0
opcache.revalidate_path = 1
```

**Check `.user.ini`, not only `php.ini`.**
The editor can save settings in `php.ini` without updating the effective PHP-FPM values.
If the settings are missing from `.user.ini`, add them to the shared file and check PHP-FPM again.
The Home Directory editor is unnecessary for this layout.
User INI settings can take five minutes to refresh in an existing request path.

Create `app/shared/public` as the site account.
Copy existing public `.user.ini`, `php.ini` and `.well-known` into their matching shared paths.
Add the three OPcache settings to the shared `.user.ini` directly if the editor omitted them.
Preserve other settings and review existing destinations before overwriting them.
Deployer links these shared paths into every release.

**After deployment, edit the shared `.user.ini` directly over SSH.**
cPanel's MultiPHP INI Editor rejects the symlinked `public_html/php.ini` with “cannot be a symbolic link.”
Use `/home/example/app/shared/public/.user.ini` for supported per-site directives, including upload limits.
Keep the existing OPcache settings. Do not replace the release symlinks with regular files.
Changes persist across deployments and can take five minutes to reach existing PHP-FPM request paths.
Some directives require server or FPM pool configuration instead of `.user.ini`.

The optional `deploy/check-fpm.py` checks the real FPM pool with disposable synthetic releases:

```bash
python3 deploy/check-fpm.py /path/to/site-fpm.sock /home/example/app/shared /home/example/app/shared/public/.user.ini
```

Run it on the server as the account user. It needs Python 3 and access to the FPM socket.
The probe expects `open_basedir` to be enabled and the three OPcache values shown above.
For a different pool configuration, adapt the probe and check release-switch behavior before launch.
It loads no Laravel application and changes no application data or live web routing.
It checks FPM behavior. The public HTTP checks still need to pass after launch.

References: [PHP user INI files](https://www.php.net/manual/en/configuration.file.per-user.php), [OPcache settings](https://www.php.net/manual/en/opcache.configuration.php), [realpath cache](https://www.php.net/manual/en/ini.core.php#ini.realpath-cache-size), [cPanel editor](https://docs.cpanel.net/cpanel/software/multiphp-ini-editor-for-cpanel/).

## Check upload limits before launch

For apps with uploads, check the effective PHP-FPM limits before launch.
CLI PHP can use different configuration.
PHP defaults to a 2 MB file limit and an 8 MB request limit, unless the host overrides them.
These defaults can reject files that Laravel accepts.

Set limits for the application in `/home/example/app/shared/public/.user.ini`.
For example:

```ini
upload_max_filesize = 50M
post_max_size = 64M
```

`upload_max_filesize` limits each file. `post_max_size` limits the entire request, including all files and form fields.
Choose a request limit above the combined size of permitted files, with room for form data.
The example does not permit multiple 50 MB files in one request.
Check `max_file_uploads` against the permitted file count. The default of 20 is sufficient for many apps.
Check web-server, proxy and provider limits too.

Direct browser uploads to R2 bypass PHP upload limits, but avatars and inbound email attachments can still pass through PHP.
For direct uploads, check bucket CORS for the production origin, upload method and request headers.

After changes, allow up to five minutes for `.user.ini` refresh and check the effective PHP-FPM values again.
The shared file persists across deployments. No root command is required for these two directives in this setup.

Reference: [PHP upload configuration](https://www.php.net/manual/en/ini.core.php#ini.upload-max-filesize).

## Check edit and delete requests before launch

A working login, `/up`, or asset response does not prove that writes work.
Some hosting configurations divert native `PUT`, `PATCH` or `DELETE` requests before PHP handles them.
One symptom is Laravel reporting “GET method is not supported” after the client sent DELETE.
This is a hosting/request compatibility issue, not a Laravel configuration or Deployer switch.
Check the actual domain; do not assume every account on the same server behaves identically.

Use an existing mutation-only route with a nonexistent ID and no authentication to compare the native verb with an override:

```bash
# Replace this path with a real DELETE-only route and a guaranteed nonexistent ID.
curl -i -X DELETE -H 'Accept: application/json' https://example.com/uploads/00000000-0000-0000-0000-000000000000
curl -i -X POST -H 'Accept: application/json' -H 'X-HTTP-Method-Override: DELETE' https://example.com/uploads/00000000-0000-0000-0000-000000000000
```

Do not follow redirects during diagnosis. Compare the response body, status and access logs: a wrong-method 405 is different from an expected CSRF/auth rejection. A route that also accepts GET can hide the problem behind a login response. These probes verify routing only; use isolated test data to verify successful edits/deletes and denied access. Keep real production records, files and mail out of smoke tests.

If the host mishandles native verbs, correct its domain-specific configuration or use Laravel's standard POST method override in application requests:

```js
// Inertia: keep its normal CSRF handling, payload and visit callbacks.
router.post(url, data, {
    headers: { 'X-HTTP-Method-Override': 'PATCH' },
});

// Plain fetch: retain the application's existing CSRF/session handling.
fetch(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
        Accept: 'application/json',
        'X-CSRF-TOKEN': csrfToken,
        'X-HTTP-Method-Override': 'DELETE',
    },
});
```

Use the intended verb (`PUT`, `PATCH` or `DELETE`) in the override. Keep existing backend routes, policies and CSRF protection. Merge other headers and preserve any JSON/form payload and error handling. Ordinary forms may use `@method(...)` or `_method`; Wayfinder `.form()` helpers already generate POST overrides where needed. No change is required for correctly working POST/GET calls or Livewire actions.

Apply this only to the application's own Laravel endpoints. Signed direct-to-storage PUTs must keep their signed method, headers and body. Add regression coverage for the actual submit/delete controls, request payload, errors and authorization, then rebuild and deploy assets. Refresh existing browser tabs to load the fix.

References: [Laravel method spoofing](https://laravel.com/docs/13.x/routing#form-method-spoofing), [Inertia custom headers](https://inertiajs.com/docs/v3/the-basics/manual-visits#custom-headers).

## Optional queue worker

Skip this section for sites without queued work. Leave `queue_worker=false` in `deploy.php`.
Otherwise, set `queue_worker=true` and adapt `deploy/queue.service.example` for the account and PHP executable.

As the site account, check lingering:

```bash
loginctl show-user "$(id -un)" -p Linger
```

If the result is `Linger=no`, run this once as root:

```bash
loginctl enable-linger example
```

Lingering starts the user manager at boot and keeps it available after logout.
It persists across reboots. It applies once per account, not once per site or deployment.

Upload the template to `~/app/shared/example-queue.service`.
As the site account, install it without starting it:

```bash
mkdir -p ~/.config/systemd/user
install -m 0644 ~/app/shared/example-queue.service ~/.config/systemd/user/example-queue.service
systemd-analyze --user verify ~/.config/systemd/user/example-queue.service
systemctl --user daemon-reload
```

After the first launch:

```bash
systemctl --user enable --now example-queue.service
systemctl --user status example-queue.service --no-pager
```

Normal deployments request `queue:restart`. The worker finishes its current job, then systemd starts it through the new `current` link.
Manual service changes use `systemctl --user`. Root is unnecessary.
Use `journalctl --user -u example-queue.service` for service logs.
Do not run duplicate system-level and user-level workers.

The template uses a 60-second job timeout. Keep the queue's `retry_after` longer than that timeout.
Retain old releases until workers and in-flight requests finish.

## Optional scheduler

Skip the scheduler for sites without scheduled tasks.
Otherwise, adapt `deploy/scheduler.cron.example` and add its line to the account's crontab after launch.
Use one scheduler per app. Replace old cleanup jobs for that app and preserve unrelated entries.
Include `shared/storage/logs/scheduler.log` in the server's log rotation policy.

## First launch

Prepare the release:

```bash
./deploy.sh --prepare
```

The command commits changes interactively, runs `composer predeploy` to install locked dependencies, audit, check, test and build, then pushes that exact commit and uploads the release.
It installs production dependencies, creates caches and checks the database and assets.
It does not run migrations or change the live web root.

Check the existing database, pending migrations and recovery plan before publication.
Stop the old app and its scheduler at the agreed cutover.
Publish the prepared release:

```bash
./deploy.sh --activate
```

Activation requires a clean checkout of the prepared release's commit. It reruns the local release gate and refuses to activate a different prepared revision. After a new advisory or check failure, fix and prepare a new release instead of bypassing the gate.

Activation runs pending migrations and selects the prepared release.
It preserves the old directory as `public_html.before-laravel`, then installs the fixed public symlink.
It refuses an unexpected existing symlink or backup conflict.
If symlink installation fails, it restores the old web directory.
The initial directory conversion is not atomic. Subsequent `current` switches are atomic.

HTTP checks compare static and PHP-executed revision markers, request `/up`, and fetch entry assets. Complete the [edit/delete request checks](#check-edit-and-delete-requests-before-launch) separately; these health checks do not exercise mutations.
A failed preparation leaves the active release unchanged.
A failure after publication reports the error and leaves the selected release in place.
There is no automatic database or code rollback.

Start the optional worker and scheduler after launch.
Enable application integrations with their required credentials.
Do not infer successful mail delivery or storage writes from configuration checks alone.

## Daily deployments and other runners

```bash
./deploy.sh
```

The same command works from a Mac or a Linux/Orb runner with PHP, Composer, Node/npm, Git, SSH and rsync.
Each runner needs SSH access, the expected host key and its private migration credentials.
Noninteractive runs require a clean, committed checkout. The wrapper rejects source changes during the build.
Do not deploy concurrently from separate runners. The recipe also enforces a remote lock.

Routine releases stay online and require no root command or FPM restart.
Each release retains its own manifest and compiled views. Old hashed assets stay available in shared storage.
The recipe currently retains all releases and hashed assets. Monitor disk usage and define cleanup before storage becomes scarce.

Zero-downtime code publication still needs compatible database changes, queued jobs and shared cache/session formats.
Use additive schema changes first. Remove old columns only after old code and jobs no longer use them.
Code rollback does not restore the database.

## Maintenance for incompatible migrations

Keep running `./deploy.sh`. When a migration would break the currently running code, declare the flag **on the migration class** before committing it. For example, replacing an ID type or dropping a column still in use can require maintenance.

```php
return new class extends Migration
{
    public bool $requiresMaintenance = true;

    // Existing up() and down() methods
};
```

Omit the flag for compatible changes. This is a convention of this Deployer recipe. Laravel's standalone `artisan migrate` does not handle it. Keep a guard at the start of a disruptive migration that refuses to change populated production tables outside maintenance mode.

- On an existing installation, the helper compares migration files in Laravel's registered paths and `database/migrations` with the migration history. If any pending migration is flagged, the whole batch runs in one maintenance window. Applied flags, ordinary releases and fresh installations with no migration history do not trigger a window.
- Both normal deployment and `--activate` use this check. `--prepare` never migrates or pauses requests. The recipe enables maintenance, takes and checks a private SQL dump, runs the migrations, switches `current`, verifies ownership of the maintenance file and reopens before HTTP checks.
- Use shared Laravel storage with the `file` maintenance driver. The deployment account needs `sha256sum`, PHP `proc_open`, `/usr/bin/mysqldump` and space for the dump. The helper creates `app/backups` if needed and writes mode-0600 files outside the web root. Adapt the binary path or database settings for other hosts. A dump covers only the configured application database. Test restores separately and manage retention.
- A backup failure aborts before schema changes and reopens the old release. An existing operator maintenance window stays under operator control. If migration or publication fails after schema work starts, check the active release and migration status before reopening. Finish the matching release or restore the matching database and code together. Never use a code-only rollback for incompatible schema changes.
- Plan separately for long-running requests, workers, other writers and database replacements. The flag does not drain those processes. A database import whose migration history already includes the change will not trigger maintenance.

For an existing site, update `deploy/DeploymentMaintenance.php`, `deploy/migrate.php` and `deploy/laravel.php` together. Preserve site-specific checks, credentials, branch and host settings. The [basic deployment](basic-deployment.md) already pauses every release and uses its own backup procedure.

[Basic deployment](basic-deployment.md) · [Queue worker setup](queue-worker-setup.md)

## Test the local deployment gate

Run `python3 laravel/deployer/test_predeploy.py` from the 0x00 repository. For an installed wrapper, pass its absolute path and branch: `python3 laravel/deployer/test_predeploy.py /path/to/app/deploy.sh main`. These tests use temporary copies and fake commands; they never push, connect to production or install dependencies.
