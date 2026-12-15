<?php

namespace Deployer;

use Deployer\Host\Host;

require __DIR__.'/vendor/deployer/deployer/recipe/laravel.php';

// Per-site settings. The reusable tasks live in deploy/laravel.php.
/** @var Host $production */
$production = host('production');
$production->setHostname('203.0.113.10')
    ->setRemoteUser('example')
    ->setPort(2200)
    ->setForwardAgent(false)
    ->setSshArguments(['-o StrictHostKeyChecking=yes', '-o BatchMode=yes'])
    ->setDeployPath('/home/example/app');

set('branch', 'main');
set('bin/php', '/opt/cpanel/ea-php83/root/usr/bin/php');
set('bin/composer', '{{bin/php}} -d allow_url_fopen=1 /home/example/bin/composer');
set('public_url', 'https://example.com');
set('expected_database', 'example_laravel_production');
set('queue_worker', false);
// Enable for LiteSpeed hosts to recycle this account's PHP workers after switching releases.
set('restart_litespeed_php', false);
set('public_root', '/home/example/public_html');

// Keep account-managed PHP settings and certificate validation files across releases.
add('shared_files', ['public/.user.ini', 'public/php.ini']);
add('shared_dirs', ['public/.well-known']);

require __DIR__.'/deploy/laravel.php';
