<?php

use Illuminate\Contracts\Console\Kernel;
use Illuminate\Support\Facades\DB;
use Symfony\Component\Console\Output\BufferedOutput;

$stage = 'validating migration credentials and release configuration';
try {
    require __DIR__.'/../vendor/autoload.php';
    require __DIR__.'/DeploymentMaintenance.php';
    $payload = base64_decode(trim(stream_get_contents(STDIN)), true);
    if ($payload === false) {
        throw new RuntimeException('Invalid migration credentials.');
    }
    $credentials = json_decode($payload, true, flags: JSON_THROW_ON_ERROR);
    foreach (['username', 'password'] as $key) {
        if (! is_string($credentials[$key] ?? null) || $credentials[$key] === '') {
            throw new RuntimeException('Missing migration credentials.');
        }
    }

    $app = require __DIR__.'/../bootstrap/app.php';
    $kernel = $app->make(Kernel::class);
    $kernel->bootstrap();
    $connection = config('database.default');
    $database = config('database.connections.'.$connection);
    $expectedDatabase = $argv[1] ?? '';
    if (! $app->isProduction() || config('app.debug') || ! $app->configurationIsCached()
        || $expectedDatabase === '' || ($database['database'] ?? null) !== $expectedDatabase
        || ($database['driver'] ?? null) !== 'mysql'
        || ! empty($database['url']) || isset($database['read']) || isset($database['write'])) {
        throw new RuntimeException('Expected cached production configuration with a single MySQL connection.');
    }

    $webDatabase = $database;
    // Override this CLI process only; the web user's cached configuration stays untouched.
    $database['username'] = $credentials['username'];
    $database['password'] = $credentials['password'];
    config(['database.connections.'.$connection => $database]);
    DB::purge($connection);
    $stage = 'connecting with the migration account';
    DB::select('SELECT 1');
    $stage = 'preparing maintenance and verifying the private backup';
    DeploymentMaintenance::begin(static function () use ($webDatabase): void {
        DeploymentMaintenance::backup($webDatabase, dirname(__DIR__, 3).'/backups');
    });
    $stage = 'applying migrations';
    $output = new BufferedOutput;
    $status = $kernel->call('migrate', ['--force' => true, '--no-interaction' => true], $output);
    fwrite(STDOUT, str_replace(array_values($credentials), '[redacted]', $output->fetch()));
    exit($status);
} catch (Throwable $exception) {
    $code = $exception instanceof PDOException ? ' SQLSTATE '.$exception->getCode().'.' : '';
    fwrite(STDERR, "Deployment stopped while $stage.$code\n");
    if (is_file(__DIR__.'/../.deployment-maintenance')) {
        fwrite(STDERR, "Maintenance remains enabled. Verify schema and release compatibility before reopening.\n");
    }
    exit(1);
}
