<?php

use Illuminate\Database\Migrations\Migrator;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;

final class DeploymentMaintenance
{
    /** @return list<string> */
    private static function pendingMaintenance(Migrator $migrator): array
    {
        if (! $migrator->repositoryExists()) {
            return [];
        }

        $ran = $migrator->getRepository()->getRan();
        if ($ran === []) {
            return [];
        }

        $files = $migrator->getMigrationFiles([...$migrator->paths(), database_path('migrations')]);
        $pending = [];
        foreach (array_diff_key($files, array_flip($ran)) as $name => $path) {
            // Anonymous migrations return an instance. Older files declare a named class.
            $migration = $migrator->getFilesystem()->getRequire($path);
            if (! is_object($migration)) {
                $migration = $migrator->resolve($name);
            }
            if (($migration->requiresMaintenance ?? false) === true) {
                $pending[] = $name;
            }
        }

        return $pending;
    }

    public static function begin(Closure $backup): void
    {
        $pending = self::pendingMaintenance(app('migrator'));
        if ($pending === []) {
            return;
        }
        if (app()->isDownForMaintenance() || config('app.maintenance.driver') !== 'file') {
            throw new RuntimeException('Expected a live site using shared file maintenance mode.');
        }

        $marker = base_path('.deployment-maintenance');
        $down = storage_path('framework/down');
        if (! app()->runningUnitTests()) {
            fwrite(STDOUT, 'Maintenance required for '.implode(', ', $pending).PHP_EOL);
        }
        try {
            if (Artisan::call('down', ['--retry' => 30, '--no-interaction' => true]) !== 0 || ! is_file($down)) {
                throw new RuntimeException('Could not enable shared maintenance mode.');
            }
            $checksum = hash_file('sha256', $down);
            if (! $checksum || file_put_contents($marker, $checksum."  storage/framework/down\n") === false) {
                throw new RuntimeException('Could not record maintenance ownership.');
            }
            $backup();
        } catch (Throwable $error) {
            // No schema writes have begun, so the previous release is still safe.
            if (is_file($down) && Artisan::call('up', ['--no-interaction' => true]) !== 0) {
                throw new RuntimeException('Check maintenance mode after failed backup.', previous: $error);
            }
            if (is_file($marker)) {
                unlink($marker);
            }
            throw $error;
        }
    }

    /** @param array<string, mixed> $database */
    public static function backup(array $database, string $directory): void
    {
        if (! is_dir($directory) && ! mkdir($directory, 0700)) {
            throw new RuntimeException('Could not create the private backup directory.');
        }
        if (is_link($directory) || ! is_writable($directory)) {
            throw new RuntimeException('The private backup directory must be writable.');
        }
        $path = $directory.'/before-release-'.basename(base_path()).'-'.gmdate('Ymd-His').'.sql';
        $command = [
            '/usr/bin/mysqldump', '--no-defaults', '--single-transaction', '--quick',
            '--skip-lock-tables', '--no-tablespaces', '--hex-blob',
            '--host='.$database['host'], '--port='.$database['port'], '--user='.$database['username'],
        ];
        if (! empty($database['unix_socket'])) {
            $command[] = '--socket='.$database['unix_socket'];
        }
        $command[] = $database['database'];
        $mask = umask(0077);
        try {
            $file = fopen($path, 'xb');
        } finally {
            umask($mask);
        }
        if (! $file) {
            throw new RuntimeException('Could not create a private backup.');
        }
        try {
            $process = proc_open($command, [0 => ['file', '/dev/null', 'r'], 1 => $file, 2 => ['file', '/dev/null', 'w']], $pipes, null, ['MYSQL_PWD' => $database['password']]);
            if (! is_resource($process) || proc_close($process) !== 0) {
                throw new RuntimeException('Database dump failed.');
            }
        } finally {
            fclose($file);
        }

        $expected = array_map(static fn (object $table): string => array_values((array) $table)[0], DB::select('SHOW TABLES'));
        self::verify($path, array_values($expected));
        fwrite(STDOUT, 'Verified private backup '.basename($path).PHP_EOL);
    }

    /** @param list<string> $expected */
    public static function verify(string $path, array $expected): void
    {
        $tables = [];
        $complete = false;
        $hasLedger = false;
        foreach (new SplFileObject($path) as $line) {
            if (! is_string($line)) {
                continue;
            }
            if (preg_match('/^CREATE TABLE `([^`]+)` /', $line, $matches)) {
                $tables[] = $matches[1];
            }
            $hasLedger = $hasLedger || str_starts_with($line, 'INSERT INTO `migrations` ');
            $complete = $complete || str_starts_with($line, '-- Dump completed');
        }
        if (! $complete || ! $hasLedger || array_diff($expected, $tables) || (fileperms($path) & 0077) !== 0) {
            throw new RuntimeException('Backup verification failed.');
        }
    }
}
