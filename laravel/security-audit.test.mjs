import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const script = fileURLToPath(new URL('./security-audit.mjs', import.meta.url));

function fixture(t) {
    const cwd = mkdtempSync(join(tmpdir(), 'security-audit-'));
    t.after(() => rmSync(cwd, { recursive: true, force: true }));
    for (const tool of ['composer', 'npm']) {
        writeFileSync(
            join(cwd, tool),
            `#!/bin/sh
[ "$1" = audit ] || exit 99
printf '%s' "$${tool}"
exit "$${tool}_status"
`,
            { mode: 0o755 },
        );
    }
    return {
        report: () => readFileSync(join(cwd, '.security-audit.log'), 'utf8'),
        run(
            mode,
            { php, js, title = 'Advisory', filter = {}, ...overrides } = {},
        ) {
            const advisories = php
                ? { example: [{ advisoryId: 'PKSA-1', title, severity: php }] }
                : [];
            const vulnerabilities = js
                ? { library: { severity: js, via: [{ title }] } }
                : {};
            const counts = {
                total: Number(Boolean(js)),
                critical: Number(js === 'critical'),
            };
            return spawnSync(process.execPath, [script, mode], {
                cwd,
                encoding: 'utf8',
                env: {
                    PATH: cwd,
                    composer: JSON.stringify({
                        advisories,
                        abandoned: [],
                        filter,
                    }),
                    composer_status:
                        php || Object.keys(filter).length ? '1' : '0',
                    npm: JSON.stringify({
                        auditReportVersion: 2,
                        vulnerabilities,
                        metadata: { vulnerabilities: counts },
                    }),
                    npm_status: js ? '1' : '0',
                    ...overrides,
                },
            });
        },
    };
}

await test('deployment records both audits, warns prominently and clears resolved findings', (t) => {
    const f = fixture(t);
    const result = f.run('deploy', { php: 'high', js: 'moderate' });
    assert.equal(result.status, 0, result.stderr);
    assert.match(result.stdout, /WARNING HIGH/);
    assert.match(f.report(), /PKSA-1/);
    assert.match(f.report(), /npm library/);
    assert.equal(f.run('strict').status, 0);
    assert.doesNotMatch(f.report(), /PKSA-1|library/);
});

await test('strict maintenance rejects even low advisories and reports both sources', (t) => {
    const f = fixture(t);
    assert.equal(f.run('strict', { php: 'low', js: 'low' }).status, 1);
    assert.match(f.report(), /PKSA-1/);
    assert.match(f.report(), /npm library/);
    assert.equal(f.run('deploy', { php: 'medium', js: 'high' }).status, 0);
});

for (const [name, input] of Object.entries({
    'critical Composer': { php: 'critical' },
    'critical npm': { js: 'critical' },
    'Composer malware filter': { filter: { example: [{ list: 'malware' }] } },
    'malicious npm package': { js: 'low', title: 'Malicious Package' },
    'unknown severity': { php: 'unknown' },
})) {
    await test(`${name} blocks deployment`, (t) => {
        const f = fixture(t);
        assert.equal(f.run('deploy', input).status, 1);
        assert.match(f.report(), /BLOCKED/);
    });
}

await test('failed scans stop deployment and retain the previous complete report', (t) => {
    const f = fixture(t);
    assert.equal(f.run('deploy', { php: 'low' }).status, 0);
    const report = f.report();
    for (const input of [
        { npm: '{"error":{}}', npm_status: '1' },
        { composer: 'offline', composer_status: '1' },
        { composer: '{}' },
        { js: 'high', npm_status: '2' },
        { composer_status: '1' },
        { npm: '{}' },
    ]) {
        const result = f.run('deploy', input);
        assert.equal(result.status, 1);
        assert.match(result.stderr, /Audit incomplete/);
        assert.equal(f.report(), report);
    }
});
