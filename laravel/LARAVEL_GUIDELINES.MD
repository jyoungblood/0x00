# Laravel Development Guidelines

For project setup, optional tooling, or Cloudflare proxy configuration, read [Laravel Setup Guidelines](LARAVEL_SETUP.MD).

## General Principles

- **Keep it simple.** Favor straightforward, readable, maintainable code.
- **Write human-readable code.** Code should be easy to follow and modify without extensive explanation.
- **Follow established Laravel conventions.** Prefer idiomatic patterns and standard architecture.
- **Use purposeful abstractions.** Add layers only when they solve a current problem or meaningfully improve clarity. Avoid overengineering and speculative work.
- **Favor convention over customization.** Use Laravel's built-in capabilities and standard approaches wherever practical.

## Laravel Boost

Use the project's [Laravel Boost](https://laravel.com/ai/boost) MCP server, follow its generated guidelines, and activate relevant installed skills. Use its documentation search and inspection tools when framework knowledge or application context is needed. Project-specific rules take precedence.

## Deployment and migrations

Prefer additive changes that let the old and new releases run together. If the live code would break during a migration, declare `public bool $requiresMaintenance = true;` on that migration class. Examples include replacing an ID type or removing a column still in use. Omit the flag for compatible changes.

This is a project convention. The Deployer recipe checks pending migrations before the batch and handles maintenance, backup and reopening. Keep a production guard in disruptive migrations so a direct `artisan migrate` cannot bypass maintenance. See [maintenance for incompatible migrations](zero-downtime-deployment.md#maintenance-for-incompatible-migrations).

## Additional Preferences

- For new projects or user-ID changes, follow the [UUIDv7 user-ID setup default](LARAVEL_SETUP.MD#uuidv7-user-ids-default).
- Use the project's pinned Pun configuration after PHP edits; review automatic fixes locally. Keep PHPStan/Larastan checks required. Follow [the required checks and security workflow](LARAVEL_SETUP.MD#pun-and-release-checks-required) for setup and releases.
- Run `composer predeploy` before every release. Low, moderate and high findings warn and allow deployment. High findings get a prominent warning. Critical or unrated vulnerabilities, reported malware, incomplete audits and failed checks block deployment. Review the gitignored `.security-audit.log` and run the strict `composer security:check` weekly. Never update dependencies automatically or bypass a failed check.

- Prefer Laravel first-party solutions, then trusted community packages, then custom implementations when existing options are unsuitable or unnecessarily complex.
- Prefer TypeScript where practical.
- Prefetch safe navigation links using framework-native capabilities; never prefetch state-changing actions or create excessive requests.
- Use [Pest by default](LARAVEL_SETUP.MD#pest-default) for Laravel tests. Keep permanent tests focused on meaningful regression protection. Clean up temporary tests you introduce and preserve existing regression coverage.
- Read product documentation and the roadmap before significant changes. Preserve existing behavior unless a change is requested; treat disabled features as intentional and retain their implementation.
