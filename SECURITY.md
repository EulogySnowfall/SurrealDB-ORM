# Security Policy

## Supported Versions

This `v2` line is **unsupported**. The versions still maintained are listed in the
[`main` branch's security policy](https://github.com/EulogySnowfall/SurrealDB-ORM/blob/main/SECURITY.md).

| Version     | SurrealDB     | Branch | Supported          |
| ----------- | ------------- | ------ | ------------------ |
| **0.21.x**  | 2.6.x – 2.7.x | `v2`   | :x: (unmaintained) |
| < 0.21.x    | -             | -      | :x:                |

> [!CAUTION]
> The `v2` line (0.21.x, SurrealDB 2.x) **is no longer maintained**: it ended with
> **0.21.62** when SurrealDB-ORM 0.39.0 shipped, and receives no further security fixes.
> It is superseded by [SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite),
> which supports SurrealDB 2.x via the official SurrealDB Python SDK v2. **Security reports
> for SurrealDB 2.x go to SurrealDB-ORM-lite**, following its security policy.

## Versioning Scheme

We follow a 3-digit versioning scheme: **X.Y.Z**

| Digit | Purpose                                   | Example        |
| ----- | ----------------------------------------- | -------------- |
| X     | LTS / breaking changes                    | 1.0.0          |
| Y     | Feature updates                           | 0.8.0 -> 0.9.0 |
| Z     | Bug fixes, security & dependency patches  | 0.9.0 -> 0.9.1 |

The `v2` line is unmaintained: it gets no further patch releases (0.21.62 is the last one).

## Reporting a Vulnerability

**For SurrealDB 2.x** (this `v2` line), report vulnerabilities to
[SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite), following its
security policy: 0.21.x receives no fixes. The steps and timeline below apply to the
maintained SurrealDB-ORM lines, listed in
[`main`'s security policy](https://github.com/EulogySnowfall/SurrealDB-ORM/blob/main/SECURITY.md).

If you discover a security vulnerability in a maintained SurrealDB-ORM line, please report it responsibly:

1. **Do NOT** open a public GitHub issue for security vulnerabilities
2. **Email** the maintainer directly at: <croteau.yannick@gmail.com>
3. Include:
   - Description of the vulnerability
   - Steps to reproduce
   - Potential impact
   - Suggested fix (if any)

### Response Timeline

- **Acknowledgment**: Within 48 hours
- **Initial Assessment**: Within 7 days
- **Fix Timeline**: Depends on severity (critical: ASAP, high: 14 days, medium: 30 days)

### What to Expect

- We will acknowledge receipt of your report
- We will investigate and validate the vulnerability
- We will work on a fix and coordinate disclosure
- Credit will be given to reporters (unless anonymity is requested)
