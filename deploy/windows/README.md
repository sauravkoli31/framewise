# Native Windows deployment

This deployment runs Framewise under the interactive Windows user so mapped SMB
drives remain visible. Persistent application state, logs, TLS state, and the
Python environment live under `F:\Framewise`. PostgreSQL 17 binaries and the
database cluster live under `F:\Framewise\postgres`; the database listens only
on `127.0.0.1:5432`.

The API listens only on `127.0.0.1:8000`. Caddy exposes
`https://192.168.100.130` to the LAN, terminates TLS, and rewrites the upstream
Host to the loopback value required by Framewise's anti-rebinding middleware.

`FRAMEWISE_SOURCE_ROOTS` uses the platform path separator: `E:\;Z:\` on
Windows. Start the services with `start-framewise.ps1` and stop them with
`stop-framewise.ps1`.

## One-time database installation

Download a PostgreSQL 17 x64 binary archive and a PostgreSQL 17 x64 pgvector
binary archive on an internet-connected machine, then copy both to the Windows
host. The pgvector archive must contain `vector.dll`, `vector.control`, and the
`vector--*.sql` extension files.

Run in an elevated PowerShell window as the interactive account that owns the
deployment (elevation is needed for the private-LAN TCP 443 firewall rule):

```powershell
.\install-postgresql.ps1 `
  -PostgreSQLArchive C:\Installers\postgresql-17-x64.zip `
  -PgvectorArchive C:\Installers\pgvector-pg17-x64.zip
```

The installer prompts for three URL-safe passwords, initializes both production
and test databases, enables `vector` and `pg_trgm`, and creates
`F:\Framewise\app\backend\.env` only when that file does not already exist.
No password is stored in this repository.

## Startup ordering

`start-framewise.ps1` starts PostgreSQL, waits for `pg_isready`, applies Alembic
migrations, and only then starts the API, worker, and Caddy. E: and the mapped
SMB Z: drive remain read-only source locations; all generated data stays on F:.

Caddy uses its internal CA. Install the generated Caddy root certificate on LAN
clients that should trust the site without a browser warning. The app has no
per-user login in this configuration, so every client on the trusted LAN can use
it; do not forward TCP 443 from the internet.
