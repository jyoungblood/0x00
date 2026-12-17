# basic deployment

Laravel on a WHM/cPanel VPS: local build → Git push → SSH pull → Composer → rsync → Artisan.
Updates use a short maintenance window.

Replace `example`, `example.com`, and `0.0.0.0` with your account, domain, and server.
Run server commands as the cPanel account, except the admin steps.

## One-time setup

- [ ] @WHM/cPanel — create the account, DNS, and HTTPS certificate.
- [ ] Enable SSH access and keys. Give the server account access to pull the Git repository.
- [ ] Select the app's required PHP version in MultiPHP Manager. Our deployment used PHP 8.3.
  - Check `php -v` over SSH. CLI and PHP-FPM must have compatible versions and extensions.
- [ ] Enable **PHP-FPM** for the domain. Do not use the inherited **FastCGI** handler, which is our servers' system default.
- [ ] Recommended: enable **OPcache** for web requests. Our machines already have it enabled.
- [ ] Put the repository on branch `main` in `/home/example/public_html`.
- [ ] Change the domain's document root to `/home/example/public_html/public` for HTTP and HTTPS.
  - For the account's main domain, follow [Change the document root in WHM](#change-the-document-root-in-whm).
  - For addon domains, use cPanel → Domains → Manage.
  - Keep `.env`, `vendor`, and the rest of the application outside the document root.
- [ ] Install Composer at `~/bin/composer` using the block below.
- [ ] If the app requires Imagick, open WHM → Software → Module Installers → PHP PECL → Manage.
  - Select the app's PHP version, then install `imagick`. [cPanel instructions](https://support.cpanel.net/hc/en-us/articles/360050028094-How-to-install-PHP-extensions-using-PECL-using-WHM)
  - Check `php --ri imagick`. Enable it for both CLI and PHP-FPM, with WebP support for photo processing.
  - The earlier deployment did not finish ImageMagick policy hardening. Have the admin review allowed formats and resource limits.
- [ ] [Provision the database and both users](#database-names-and-users) from the local app root.
- [ ] Finish the generated local `.env.production` before uploading it.
  - Set `APP_ENV=production`, `APP_DEBUG=false`, `APP_URL=https://example.com`, and `SESSION_SECURE_COOKIE=true`.
  - Check the generated MySQL settings and add production email and storage credentials. If the app uses R2, add its R2 configuration.
  - Keep `.env` out of Git. Use `QUEUE_CONNECTION=sync` until queued jobs have a managed worker.
- [ ] For a **new** app with an empty `APP_KEY`, run these commands locally. Keep the same key for every later deployment. The upload refuses to overwrite an existing server `.env`.

```bash
php artisan key:generate --env=production --force
ssh -p 2200 example@0.0.0.0 'umask 077; set -C; cat > ~/public_html/.env' < .env.production
```

- [ ] Install PHP dependencies on the server.

```bash
cd ~/public_html
php -d allow_url_fopen=1 ~/bin/composer install --no-dev --prefer-dist --no-interaction --optimize-autoloader
```

- [ ] Check that the account owns the app and PHP-FPM can write to `storage/` and `bootstrap/cache/`.
  - R2 does not remove this requirement. Our account owned both directories and ran its own PHP-FPM pool.
  - Existing writable permissions are enough. Do not change ownership to `nobody` or use `777`.
- [ ] If the app uses local public uploads, run `php artisan storage:link`. R2-only uploads do not need this.

## Database names and users

For a **new site**, add `/.env.production` and `/.env.deploy` to the app's `.gitignore`. Run `composer install` locally.
Use the site's cPanel SSH account with a verified host key, key-based login and [UAPI](https://api.docs.cpanel.net/cpanel/introduction) access.

Run the shared [provision-database.sh](provision-database.sh) once from the local Laravel Git root with Python 3 installed. Adjust the path to your 0x00 checkout.

```bash
bash ../0x00/laravel/provision-database.sh example@0.0.0.0 2200
```

The script creates `example_laravel_production` and verifies these grants on that database only.

| User | Purpose | Privileges |
| --- | --- | --- |
| `example_web` | Web requests and queue workers | SELECT, INSERT, UPDATE, DELETE |
| `example_deploy` | Deployment migrations | SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES |

It generates a separate random 32-character password for each user with uppercase and lowercase letters, digits and symbols. It writes two private files locally (mode `600`).

- `.env.production` starts from `.env.example` with the web login, MySQL on `127.0.0.1:3306`, production mode, debug off and an empty `APP_KEY`. [Finish and upload it](#one-time-setup) as `.env`.
- `.env.deploy` holds `DEPLOY_DB_USERNAME` and `DEPLOY_DB_PASSWORD`. Keep it local for future migrations.

Leave the script in 0x00. Nothing needs deleting on the server. Create `example_laravel_local` separately on your development machine and use local credentials in `.env`.

**Existing site or interrupted setup?** The script refuses existing files, databases or users. After a partial failure, keep the private files and inspect cPanel. Complete only missing steps using the grants above. For an existing installation, preserve its web credentials and `APP_KEY` and use [credentials.env.example](deploy/credentials.env.example) to configure a private local `.env.deploy` if needed.

Copy the [deploy helper folder](deploy/) into the app's local root alongside `deploy.sh`. Commit these helper files.
`deploy.sh` sends migration credentials through SSH stdin. It does not upload the credentials file.
The migration helper changes credentials only in its PHP process. Laravel's cached web configuration keeps `example_web`.
It requires production mode, `APP_DEBUG=false`, and the database named by `EXPECTED_DATABASE` in `deploy.sh`.
Database URLs and separate read/write connections need an adapted helper.

## Change the document root in WHM

This is the API Shell process used on WHM 138. Sign in to WHM as **root**.
Example: account `example`, with primary domain `example.com`.

1. Check that `/home/example/public_html/public/index.php` exists.
2. Open **Server Configuration → Tweak Settings → System**.
3. Set **cPanel & WHM API shell (for developers)** to **On**, then save.
4. Open **Development → API Shell** (API Shell for WHM).
5. Select **WHM API version v1** and function **`set_primary_domain_docroot`**.
6. Under **Variables**, enter these key/value pairs. Click **Add** for the second row:

| Key | Value |
| --- | --- |
| `username` | `example` |
| `docroot` | `public_html/public` |

Use the actual cPanel username. It selects that account's primary domain, so there is no `domain` parameter.
The `docroot` value is relative to the account's home directory, without a leading slash.

7. Click **Submit**.
8. Check the response: `metadata.result: 1`, `metadata.reason: OK`, and `data.documentroot: /home/example/public_html/public`.
9. Open the domain over HTTP and HTTPS to check the site.

This changes the selected account's primary domain and its aliases. Other accounts keep their document roots.
Enabling API Shell alone does not change any document root. [WHM API Shell instructions](https://docs.cpanel.net/whm/development/api-shell-for-whm/)

## Install Composer once

Our server had neither `composer` on PATH nor `/opt/cpanel/composer/bin/composer`.
This installs it under the account, with a checksum check and a command-only `allow_url_fopen` override. [Official installer](https://getcomposer.org/download/)

```bash
(
set -e
mkdir -p "$HOME/bin"
cd "$(mktemp -d)"
curl -fsS https://getcomposer.org/installer -o composer-setup.php
curl -fsS https://composer.github.io/installer.sig -o composer-setup.sig
php -d allow_url_fopen=1 -r 'if (!hash_equals(trim(file_get_contents("composer-setup.sig")), hash_file("sha384", "composer-setup.php"))) { fwrite(STDERR, "Checksum verification failed\n"); exit(1); } require "composer-setup.php";' -- --install-dir="$HOME/bin" --filename=composer
)
```

## Deploy from your Mac

- [ ] Complete the [required Pun and release-check setup](LARAVEL_SETUP.MD#pun-and-release-checks-required), including the `composer predeploy` script and isolated test environment.
- [ ] Copy [deploy.sh](deploy.sh), [monitor.sh](monitor.sh), [security-audit.mjs](security-audit.mjs) and [security-audit.test.mjs](security-audit.test.mjs) into the app root. Ignore `/.security-audit.log*`. Low, moderate and high findings warn and allow deployment. High findings get a prominent warning. Critical or unrated vulnerabilities, reported malware, incomplete audits and failed checks block deployment.
- [ ] Copy [deploy/](deploy/) and configure the private `.env.deploy` file as described above.
- [ ] Set the SSH account, server, port, and paths in both scripts. The sample port is `2200`.
- [ ] Set `EXPECTED_DATABASE` in `deploy.sh` to `$account_laravel_production`.
- [ ] Use the **Laravel recipe** in `deploy.sh`, including Composer, asset upload, migrations, and cache commands.
  - The generic Git push/pull script alone is not enough.
  - Keep `RESTART_QUEUE=0` until [queue workers](queue-worker-setup.md) are configured.
- [ ] Keep `.env`, `.env.production`, `.env.deploy`, `vendor/`, `node_modules/`, and `public/build/` ignored by Git.
- [ ] Review local changes. The script stages and commits **all** changes, then pushes `main`.
- [ ] Back up the production database before migrations. Run only one deployment at a time.
- [ ] Run `bash deploy.sh`.
  - Locally: `composer predeploy` (locked installs, audits, Pun, Larastan, tests and build) → check manifest → normalize permissions → commit/push. A failed check stops before production access.
  - Server: `down` → pull → Composer install → rsync → `config:cache` → migrations as the deploy user → `optimize` → optional `queue:restart` → `up`.
- [ ] Open the site and check login, styles, scripts, uploads, and email.
- [ ] Check edit/delete request handling too; follow [HTTP method compatibility checks](zero-downtime-deployment.md#check-edit-and-delete-requests-before-launch). Use isolated test data for successful writes.
- [ ] Run `bash monitor.sh` to follow `storage/logs/laravel.log`.

Node stays on your Mac. Rsync uploads the full `public/build/` folder, including its manifest.
Old hashed assets stay available because the script does not use `rsync --delete`.

## Fixes from the first deployment

| Symptom | Fix |
| --- | --- |
| Missing `vendor/autoload.php` | Install Composer dependencies before Artisan commands. |
| Composer reports missing `ext-imagick` | Install Imagick for the correct PHP version. Do not use `composer update` or ignore the requirement. |
| DELETE/PATCH arrives as GET or returns a wrong-method 405 | Compare native and POST override requests; see [method checks](zero-downtime-deployment.md#check-edit-and-delete-requests-before-launch). Preserve CSRF and authorization. |
| Missing Vite manifest | Build locally and upload all of `public/build/`. Git ignores it. |
| Assets return 403 after rsync | Use directories `755` and files `644` in the local build. The script does this before rsync preserves permissions. |
| macOS rsync rejects numeric `--chmod` | Use the script's local `find`/`chmod` steps instead. |
| Artisan exits silently, with no Laravel log | Run the diagnostic command below over SSH. Keep web debugging off. |

```bash
php -d display_errors=1 -d display_startup_errors=1 -d error_reporting=-1 artisan --version
```

If deployment fails after maintenance starts, fix the error and rerun the script.
Maintenance stays enabled until deployment succeeds. Do not bring an incomplete deployment online.
`monitor.sh` follows Laravel's log only. Startup errors can appear in PHP-FPM or Apache logs.

Next: [zero downtime deployment](zero-downtime-deployment.md) · [queue worker setup](queue-worker-setup.md)
