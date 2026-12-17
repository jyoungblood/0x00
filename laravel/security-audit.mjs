import { spawnSync } from 'node:child_process';
import { renameSync, writeFileSync } from 'node:fs';

const mode = process.argv[2];
if (!['deploy', 'strict'].includes(mode) || process.argv.length !== 3) {
    throw new Error('Usage: node security-audit.mjs deploy|strict');
}

const report = '.security-audit.log';
const findings = [];
const failures = [];

function requireValid(condition) {
    if (!condition)
        throw new Error('incomplete or inconsistent audit response');
}

function finding(severity, detail) {
    const text = detail.replace(/\p{Cc}/gu, ' ');
    if (
        ![
            'info',
            'low',
            'moderate',
            'medium',
            'high',
            'abandoned',
            'critical',
            'blocked',
        ].includes(severity)
    ) {
        severity = 'unrated';
    }
    if (
        /\b(malware|malicious (package|crate|dependency)|malicious code in|MAL-\d{4}-\d+)\b/i.test(
            text,
        )
    ) {
        severity = 'malware';
    }
    findings.push({ severity, text });
}

// Exit 1 can mean either findings or a failed request. Require a complete report.
function audit(tool, args, parse) {
    try {
        const result = spawnSync(tool, ['audit', ...args], {
            encoding: 'utf8',
            stdio: ['ignore', 'pipe', 'inherit'],
            maxBuffer: 32 * 1024 * 1024,
            timeout: 120_000,
        });
        if (result.error) throw result.error;
        if (![0, 1].includes(result.status)) {
            throw new Error(
                `audit exited with ${result.signal ?? result.status}`,
            );
        }
        const data = JSON.parse(result.stdout);
        requireValid(data && !data.error);
        parse(data, result.status);
    } catch (error) {
        const reason =
            error instanceof SyntaxError ? 'invalid JSON' : error.message;
        failures.push(`${tool} audit failed (${reason})`);
    }
}

function entries(group) {
    requireValid(
        group &&
            typeof group === 'object' &&
            (!Array.isArray(group) || !group.length),
    );
    return Object.entries(group);
}

audit(
    'composer',
    ['--locked', '--no-interaction', '--format=json', '--abandoned=fail'],
    (data, status) => {
        for (const [name, advisories] of entries(data.advisories)) {
            requireValid(Array.isArray(advisories) && advisories.length);
            for (const item of advisories) {
                requireValid(item.title && item.advisoryId);
                finding(
                    item.severity,
                    `Composer ${name} — ${item.advisoryId} ${item.title} ${item.link ?? ''}`,
                );
            }
        }
        for (const [name, replacement] of entries(data.abandoned)) {
            finding(
                'abandoned',
                `Composer ${name} — ${replacement ?? 'no replacement listed'}`,
            );
        }
        for (const key of ['filter', 'malware', 'cooldown']) {
            for (const [name, details] of entries(data[key] ?? {})) {
                finding(
                    'blocked',
                    `Composer ${key} match for ${name} — ${JSON.stringify(details)}`,
                );
            }
        }
        requireValid(!entries(data['unreachable-repositories'] ?? {}).length);
        requireValid(!entries(data['ignored-advisories'] ?? {}).length);
        requireValid(status === Number(findings.length > 0));
    },
);

audit(
    'npm',
    ['--package-lock-only', '--include=dev', '--audit-level=low', '--json'],
    (data, status) => {
        const packages = entries(data.vulnerabilities);
        const counts = data.metadata?.vulnerabilities;
        requireValid(
            data.auditReportVersion === 2 && counts?.total === packages.length,
        );
        requireValid(
            counts.critical ===
                packages.filter(([, item]) => item.severity === 'critical')
                    .length,
        );
        for (const [name, item] of packages) {
            requireValid(Array.isArray(item.via) && item.via.length);
            let severity = item.severity;
            const causes = item.via.map((via) => {
                if (typeof via === 'string') return via;
                requireValid(via.title);
                if (via.severity === 'critical') severity = 'critical';
                return `${via.title} ${via.url ?? ''}`;
            });
            const fix = item.fixAvailable;
            const target = fix?.version
                ? `update ${fix.name} to ${fix.version}`
                : fix
                  ? 'fix available'
                  : 'review manually';
            finding(severity, `npm ${name} — ${causes.join(', ')} (${target})`);
        }
        requireValid(
            status ===
                Number(packages.some(([, item]) => item.severity !== 'info')),
        );
    },
);

const blockers = ['critical', 'malware', 'blocked', 'unrated'];
const blocked = findings.some(
    ({ severity }) => mode === 'strict' || blockers.includes(severity),
);
const high = findings.filter(({ severity }) => severity === 'high').length;
const label =
    blocked || failures.length
        ? 'BLOCKED'
        : high
          ? 'WARNING HIGH'
          : findings.length
            ? 'WARNING'
            : 'OK';
const count = findings.length;
const summary = failures.length
    ? 'Security BLOCKED — incomplete audit'
    : `Security ${label} — ${count} finding${count === 1 ? '' : 's'} (${high} high). See ${report}`;
const lines = findings.map(
    ({ severity, text }) => `[${severity.toUpperCase()}] ${text}`,
);
if (blocked || failures.length) {
    console.error([...lines, ...failures, summary].join('\n'));
} else {
    console.log(summary);
}

if (failures.length) {
    console.error(
        'Audit incomplete. Any existing report is from the last complete scan.',
    );
} else {
    const temp = `${report}.${process.pid}`;
    writeFileSync(
        temp,
        [summary, new Date().toISOString(), ...lines, ''].join('\n'),
        {
            flag: 'wx',
            mode: 0o600,
        },
    );
    renameSync(temp, report);
}
if (blocked || failures.length) process.exitCode = 1;
