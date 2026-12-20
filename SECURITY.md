# Security Policy

## Supported Versions

Two release lines are maintained:

| Version     | SurrealDB     | Branch | Supported          |
| ----------- | ------------- | ------ | ------------------ |
| **0.40.x**  | 4.x (>= 4.0)  | `main` | :white_check_mark: |
| **0.39.x**  | 3.2.x – 3.3.x | `v3`   | :white_check_mark: |
| **0.21.x**  | 2.6.x – 2.7.x | `v2`   | :x: (unmaintained) |
| any other   | -             | -      | :x:                |

`main` supports **SurrealDB 4.x** (floor 4.0, tested against 4.0.2 as of ORM
0.40.1) from ORM 0.40.0. Security fixes on `main` ship in the current minor
only.

The 0.39.x line supports **SurrealDB 3.2.x – 3.3.x** (tested against 3.3.5 as
of ORM 0.35.7); 3.1.x and earlier are not supported there. From 0.39.10 it is
released from the permanent `v3` branch, which receives bug and security fixes
only, until
[SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite)
covers SurrealDB 3.x. Security fixes on this line ship in 0.39.x only —
upgrade from 0.38.x, which needs no server upgrade. Stay on 0.39.x while your server runs SurrealDB 3.x; moving to 0.40.x
needs a SurrealDB 4.x server (see
[Upgrading to SurrealDB 4](https://github.com/EulogySnowfall/SurrealDB-ORM/blob/main/docs/upgrading-to-surrealdb-4.md)).

The `v2` line (0.21.x, SurrealDB 2.x) is **no longer maintained from 0.39.0**:
0.21.62 is its last release and it receives no further fixes, security fixes
included. Users of SurrealDB 2.x should move to
[SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite), and
report vulnerabilities affecting SurrealDB 2.x there.

## Versioning Scheme

We follow a 3-digit versioning scheme: **X.Y.Z**

| Digit | Purpose                                   | Example        |
| ----- | ----------------------------------------- | -------------- |
| X     | LTS / breaking changes                    | 1.0.0          |
| Y     | Feature updates                           | 0.8.0 -> 0.9.0 |
| Z     | Bug fixes, security & dependency patches  | 0.9.0 -> 0.9.1 |

Security patches automatically bump the **patch (Z)** digit via CI workflows.

## Reporting a Vulnerability

If you discover a security vulnerability in SurrealDB-ORM, please report it responsibly:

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
