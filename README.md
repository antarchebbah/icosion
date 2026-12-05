# Icosion

Icosion is an offline-first educational quiz platform. The backend is being rebuilt on **Laravel Rust** with SQLite as the initial self-hosted database and a versioned API for learner clients.

## Stack

- Rust 1.99+
- Laravel Rust 0.1.2 (Axum + Tokio underneath)
- SQLite through Laravel Rust's SQLx database layer
- Versioned API: `/api/v1`
- Offline-first learner client with local content packs and queued progress synchronization

## Prerequisites

Install Rust 1.99 or newer and Cargo. SQLite's native build dependencies may require a C compiler on your platform.

## Setup (PowerShell)

```powershell
git clone https://github.com/antarchebbah/icosion.git
cd icosion
Copy-Item .env.example .env
New-Item -ItemType Directory -Force database | Out-Null
cargo build
cargo run -- key:generate
cargo run -- migrate
cargo run -- db:seed
cargo run
```

The server exposes `GET /health` and the versioned API health endpoint `GET /api/v1/health`. The default local database is `database/icosion.sqlite`; the application falls back to it when no `DATABASE_URL` is supplied. To use another database, set both `DB_CONNECTION` and `DATABASE_URL` explicitly.

## Architecture direction

- **Backend:** Laravel Rust modular monolith, SQLite first.
- **Content:** stable question IDs shared across English and French translations; categories, subcategories, question options, explanations, and exam provenance.
- **Learner experience:** offline-first client with local question/content storage and queued progress synchronization.
- **Administration:** authenticated admin area for question CRUD, category management, imports, user read-only views, and AI-assisted explanations/options.
- **Synchronization:** separate content-pack synchronization and learner-progress synchronization; conflict-safe and idempotent APIs.
- **Quality:** versioned migrations, unit/integration tests, formatting, Clippy, and CI gates.

## Recovery

The historical `icosion_platform` repository remains available as a source for the existing content taxonomy, Algiers identity registry, import rules, question schemas, admin contracts, and synchronization specifications. Those contracts are being migrated deliberately; legacy credentials and deployment files are not copied.

## License

MIT

## Restoring the Algiers taxonomy

The bundled Algiers taxonomy is validated as JSON and seeded with deterministic UUIDv5 identifiers. The default seeder creates the 50 curriculum module categories, their French names, and one General subcategory per module.

```powershell
cargo run -- migrate
cargo run -- db:seed
```

The source taxonomy does not contain English module names, so the seeder does not fabricate English translations. Question-level imports will attach English and French translations to the same durable question identity.
# icosion
# icosion
