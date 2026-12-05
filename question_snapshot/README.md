# Icosion question snapshot compiler

Last reviewed: 2026-08-22

The question snapshot compiler is the controlled publication tool for Icosion content. It converts reviewed quiz JSON and curriculum metadata into deterministic SQLite content packs for the offline Flutter application and into a D1-compatible read model for the online Hono Edge service.

## Runtime boundaries

| Runtime | Content boundary | Mutable learner or control-plane data |
|---|---|---|
| `icosionapp` | Reads compiler-produced SQLite packs from Flutter assets and opens the selected pack read-only. | Local learner state remains in the app's separate SQLite database. |
| `icosionweb` | Reads questions and catalog data through the Hono Edge API. | Firebase identity and learner mutations are handled through the Edge API. |
| `icosionadmin` | Uses the Hono admin API for catalog, authoring, import, publication, audit, and operational views. | Admin authorization is enforced by Firebase identity, Hono RBAC, and the Cloudflare Access perimeter. |
| `edge` | Reads the published D1 content model and R2 publication artifacts. | Hono owns governed writes, import requests, publication state, audit data, and learner sync. |

The compiler is the only component that normalizes reviewed question content into the shared SQLite contract. Frontends do not write content directly, and the Edge API does not rebuild content from application rows.

## Current contract

| Field | Value |
|---|---|
| Compiler version | `10.1.0` |
| Content schema | `10` |
| Manifest version | `3` |
| Exam parser version | `3` |
| Identity epoch | `2` |
| Generated outputs | Per-pack SQLite databases, checksums, manifests, taxonomy and identity metadata, build summaries, quality reports, and an optional merged `full_questions.db` |

The canonical data contract is [`DATA_CONTRACT.md`](DATA_CONTRACT.md). Update it when durable identity, response types, curriculum, provenance, or publication rules change.

## Rust import preparation (read-only)

The Rust domain pipeline can inspect the ordered Algiers source files and produce a
machine-readable taxonomy-resolution report. Run from the repository root:

```powershell
cargo run --locked --bin question_import_prepare -- --later-input-wins `
  question_snapshot/data/algiers/algiers_quizzes1.json `
  question_snapshot/data/algiers/algiers_quizzes2.json `
  > .\algiers-import-review.json
```

The CLI preserves the supplied file order, fingerprints the exact input contents,
deduplicates by source question ID, and resolves categories against the bundled
reviewed Algiers curriculum. Its JSON report includes resolved and quarantined
counts plus row-level diagnostics. A `review_required` status means taxonomy
evidence needs editorial review before persistence.

This command is intentionally read-only. It does not create or update database
records. The persistence API remains a separate operation and must be invoked by
a configured application/database runtime after the report has been reviewed.
Without `--later-input-wins`, conflicting revisions are rejected by default.

## Source and identity rules

The configured source registry is [`data/packs.json`](data/packs.json). Every source directory containing `*_quizzes*.json` must have a registered pack ID, label, taxonomy policy, and stable identity authority or identity registry.

For the Algiers pack, the ordered source set is mandatory:

```text
1. data/algiers/algiers_quizzes1.json
2. data/algiers/algiers_quizzes2.json
```

The second file is a reviewed correction or extension overlay. When a source UUID has conflicting revisions, every Algiers build must pass `--duplicate-revision-policy later-input-wins`; the later file wins because the explicit reviewed file order is authoritative. Timestamps such as `updatedAt` do not override that order.

Stable public identity is carried by compiler-generated `source_key` values and question `revision_hash` values. Snapshot-local integer IDs are joins inside one database and must not be exposed as cross-runtime identifiers.

## Build Flutter packs

This section explains how to build the SQLite databases used by the Flutter application. Run every command from the repository root:

```powershell
cd C:\Users\antar\Documents\GitHub\icosion_platform
```

### Step 1: Choose a fixed build timestamp

A fixed timestamp makes the generated files reproducible. This is useful when you want to compare two builds or review a Git diff.

```powershell
$env:SOURCE_DATE_EPOCH = '0'
```

Keep this variable set while the build runs. Remove it afterwards:

```powershell
Remove-Item Env:\SOURCE_DATE_EPOCH
```

### Step 2: Choose the explanation content

The default is `--full-explanation`, which keeps both the explanation for the question and the explanations for each answer option. Add one, and only one, of the following flags:

```powershell
# Default: keep question and option explanations
--full-explanation

# Keep question explanations; remove option explanations
--without-options-explanation

# Keep option explanations; remove question explanations
--without-questions-explanation

# Remove every question and option explanation
--without-all-explanation
```

Use `--without-all-explanation` when the Flutter asset should be smaller or when explanations will be delivered by another service. Use `--full-explanation` for the normal offline learning experience. The two partial profiles are useful when only one kind of explanation should be available.

### Step 3: Choose whether quarantined questions are allowed

Do not add any quarantine override for a normal or release-quality build. Without an override, quarantined questions are excluded and the compiler validates the source strictly.

For temporary editorial investigation only, the lower-level compiler may support an explicit quarantine allowance. That allowance must not be used for a production Flutter asset because it can publish data that the quality checks have identified for review.

### Step 4: Build all registered packs

The following example builds every registered non-empty university pack and the merged full pack, without any explanations and without allowing quarantined questions:

```powershell
$env:SOURCE_DATE_EPOCH = '0'
py -3 .\tools\question_snapshot\build_university_packs.py `
  --without-all-explanation
Remove-Item Env:\SOURCE_DATE_EPOCH
```

The builder stages files in a temporary directory, validates them, and replaces the published pack directory atomically. If validation fails, the previous published assets remain in place.

### Common Flutter build use cases

To build only the Algiers pack with no explanations:

```powershell
$env:SOURCE_DATE_EPOCH = '0'
py -3 .\tools\question_snapshot\build_university_packs.py `
  --packs-algiers-only `
  --without-all-explanation
Remove-Item Env:\SOURCE_DATE_EPOCH
```

To build only Constantine and Oran with question explanations but without option explanations:

```powershell
$env:SOURCE_DATE_EPOCH = '0'
py -3 .\tools\question_snapshot\build_university_packs.py `
  --packs "constantine oran" `
  --without-options-explanation
Remove-Item Env:\SOURCE_DATE_EPOCH
```

To build only the merged full pack with all explanations:

```powershell
$env:SOURCE_DATE_EPOCH = '0'
py -3 .\tools\question_snapshot\build_university_packs.py `
  --packs-full-only `
  --full-explanation
Remove-Item Env:\SOURCE_DATE_EPOCH
```

To publish separate university packs and skip the merged full pack:

```powershell
$env:SOURCE_DATE_EPOCH = '0'
py -3 .\tools\question_snapshot\build_university_packs.py `
  --without-full-pack `
  --without-all-explanation
Remove-Item Env:\SOURCE_DATE_EPOCH
```

Use `--remove-legacy-seed` only when you intentionally want to delete the old root seed after the new pack catalog has passed validation. It does not remove source JSON or learner data:

```powershell
$env:SOURCE_DATE_EPOCH = '0'
py -3 .\tools\question_snapshot\build_university_packs.py `
  --without-all-explanation `
  --remove-legacy-seed
Remove-Item Env:\SOURCE_DATE_EPOCH
```

### Step 5: Find and understand the generated files

A successful build writes assets below `icosionapp/assets/database/packs/`. The important files are the SQLite database, its checksum, its manifest, the catalog, and the quality report:

```text
icosionapp/assets/database/packs/algiers_questions.db
icosionapp/assets/database/packs/algiers_questions.db.sha256
icosionapp/assets/database/packs/algiers_questions.db.manifest.json
icosionapp/assets/database/packs/catalog.json
icosionapp/assets/database/packs/reports/algiers_data_quality_report.json
```

The manifest records the explanation profile and database identity. The quality report records errors, warnings, question counts, and quarantine decisions. Read these files before committing a generated asset.

The Flutter app validates each selected pack using its manifest and checksum, copies it to the active content location, and opens it read-only. Learner state remains in a separate local SQLite database, so changing packs does not delete attempts, notes, marks, or settings.

### Optional release wrapper

The release wrapper creates a complete Flutter asset set, runs platform-pack validation, and exports the same full pack for Edge:

```powershell
.\tools\question_snapshot\build-platform-release.ps1 `
  -OutputRoot (Join-Path $env:TEMP 'icosion-platform-release') `
  -VerifyDeterminism
```

Do not use a production or staging destination as `-OutputRoot`. This wrapper creates local artifacts; remote D1 and R2 publication is a separate approved operation.

## Build the online Edge read model

The Edge read model uses the same reviewed question JSON as Flutter. The main difference is that the output is a SQLite review copy plus a Cloudflare D1 SQL seed.

### Step 1: Start from the repository root

```powershell
cd C:\Users\antar\Documents\GitHub\icosion_platform
$env:SOURCE_DATE_EPOCH = '0'
```

### Step 2: Build a strict Algiers Edge database

This is the recommended release-style command. Notice that it does **not** include `--allow-quarantined-questions`:

```powershell
py -3 .\tools\question_snapshot\import_questions_db_to_hono.py `
  --input .\tools\question_snapshot\data\algiers\algiers_quizzes1.json `
  --input .\tools\question_snapshot\data\algiers\algiers_quizzes2.json `
  --pack-id algiers `
  --pack-label 'Algiers' `
  --duplicate-revision-policy later-input-wins `
  --without-all-explanation `
  --overwrite
Remove-Item Env:\SOURCE_DATE_EPOCH
```

The two `--input` arguments are intentional. Their order matters because the second Algiers file is the reviewed later input. `--duplicate-revision-policy later-input-wins` tells the compiler to use that order when duplicate question revisions conflict.

### Step 3: Select an explanation profile

Use exactly one explanation shortcut when you want an explicit choice:

```powershell
# Everything included
--full-explanation

# Question explanations only
--without-options-explanation

# Option explanations only
--without-questions-explanation

# No question or option explanations
--without-all-explanation
```

The equivalent long form is:

```powershell
--explanation-profile full-explanation
--explanation-profile without-option-explanation
--explanation-profile without-question-explanation
--explanation-profile without-all-explanation
```

Do not combine the long form with a shortcut. The command-line parser rejects conflicting choices.

### Step 4: Understand quarantine behavior

For a strict build, simply omit `--allow-quarantined-questions`. The compiler excludes quarantined source rows and fails closed when the source cannot satisfy the required publication rules.

The optional `--allow-quarantined-questions` flag is only for editorial review and cross-platform investigation. It can help inspect a damaged or incomplete snapshot, but it is not appropriate for a production or release build. If quarantined rows remain, the Hono health endpoint stays `not_ready`.

### Step 5: Check the outputs

The default Edge output directory is `edge/data/`. It contains a reviewable SQLite database, a D1 SQL seed, checksums, an Edge manifest, a build summary, and a quality report. Confirm that the report says `buildStatus: passed` and that its `explanationProfile` matches your selected option before loading the SQL into local D1.

For local-only D1 verification, use a disposable database:

```powershell
cd .\edge
pnpm dlx wrangler@4.125.0 d1 execute QUESTIONS_DB `
  --local `
  --file .\data\questions.d1.sql
pnpm dev
```

Then check `http://localhost:8787/api/v1/health` and the public question routes. Do not add `--remote` during ordinary local development.

The lower-level export command is useful when a validated Flutter database already exists:

```powershell
py -3 .\tools\question_snapshot\export_validated_pack_to_hono.py `
  --sqlite .\path\to\full_questions.db `
  --compiler-manifest .\path\to\full_questions.db.manifest.json `
  --compiler-sha256 .\path\to\full_questions.db.sha256 `
  --build-summary .\path\to\full_build_summary.md `
  --quality-report .\path\to\full_data_quality_report.json `
  --pack-id full `
  --pack-label 'Full Pack' `
  --sqlite-out .\edge\data\questions.db `
  --d1-sql-out .\edge\data\questions.d1.sql `
  --manifest-out .\edge\data\edge_manifest.json `
  --build-summary-out .\edge\data\build_summary.md `
  --quality-report-out .\edge\data\data_quality_report.json `
  --overwrite
```

Use a local disposable D1 database for local verification. A remote D1 command is a state-changing operation and must be reviewed and explicitly approved separately:

```powershell
Set-Location .\edge
pnpm dlx wrangler@4.125.0 d1 execute QUESTIONS_DB `
  --local `
  --file .\data\questions.d1.sql
pnpm dev
```

Then check `http://localhost:8787/api/v1/health` and the public question routes. Do not run the same command with `--remote` against staging or production as part of ordinary local development.

## Validate pack parity

Validate a generated catalog and its artifacts before a release:

```powershell
py -3 .\tools\question_snapshot\validate_platform_pack_parity.py `
  --catalog .\icosionapp\assets\database\packs\catalog.json `
  --report-out .\scratch\platform-pack-parity.json
```

For a strict candidate comparison, build the Flutter reference and Edge export from the same ordered input files in one temporary release directory. The validator checks database integrity, schema version, required tables, manifests, checksums, question counts, source keys, and pack metadata. A failed check must block publication.

The integration workflow uses the same principle: it builds the canonical content artifacts, loads a disposable local D1 database, starts only the Hono Worker, and verifies the Edge health and question contract. It does not require a second application backend.

## External JSON authoring transition

The admin authoring source is an external JSON package reviewed through the admin control plane. [`authoring_transition.py`](authoring_transition.py) converts a read-only snapshot into a deterministic import package without issuing database writes:

```powershell
py -3 .\tools\question_snapshot\authoring_transition.py build `
  --snapshot .\path\to\authoring_snapshot.source.json `
  --out .\scratch\authoring-import.json

py -3 .\tools\question_snapshot\authoring_transition.py compare `
  --expected .\scratch\authoring-import.json `
  --actual .\path\to\approved-authoring-import.json `
  --out .\scratch\authoring-equivalence.json
```

The package records `source_kind: external_json`, a content snapshot checksum, normalized question revisions, quiz relationships, source counts, and the original source snapshot. A question listed in the snapshot `quarantines` array is retained in `question_revisions` with state `quarantined` and its original review reason; it is not silently dropped. The governed ADMIN_DB import creates the corresponding unpublished review item. An editor saves a repaired immutable revision as `draft`, submits it as `in_review` only when structural validation passes, and an authorized reviewer moves it to `approved`. Publication is a separate queued request; the revision becomes `published` only when the approved content release is compiled and promoted. The public compiler output continues to exclude quarantined rows, so draft saves never modify public QUESTIONS_DB.

The Hono admin review endpoints are:

```text
GET   /api/v1/admin/review-queue
GET   /api/v1/admin/review-queue/:questionKey
PATCH /api/v1/admin/review-queue/:questionKey
POST  /api/v1/admin/review-queue/:questionKey/submit-review
POST  /api/v1/admin/review-queue/:questionKey/approve
POST  /api/v1/admin/review-queue/:questionKey/request-changes
POST  /api/v1/admin/review-queue/:questionKey/publication-requests
```

An operator must review the package and use the governed Hono admin import and publication flow. The compiler and package builder never write directly to remote D1 or R2.

## Git LFS and large artifacts

The reviewed overlay JSON and selected generated databases are stored with Git LFS rules in the repository. A new checkout should initialize LFS before compiling:

```powershell
git lfs install
git lfs pull
```

Verify that a large input is a real file rather than a pointer before a build:

```powershell
Get-Item .\tools\question_snapshot\data\algiers\algiers_quizzes2.json |
  Select-Object FullName, Length
```

Do not commit local databases, learner state, `.env` files, `.dev.vars`, or generated scratch output. The repository's `.gitattributes` and `.gitignore` rules distinguish reviewable publication artifacts from local runtime data.

## Tests

Run the compiler and publication tests from the repository root:

```powershell
py -3 -m unittest discover `
  -s tools\question_snapshot `
  -p 'test_*.py'
```

The retained test suite covers source discovery, deterministic builds, identity and schema validation, Flutter and Edge exports, parity checks, authoring-package normalization, publication jobs, and promotion guardrails.

Run the retained application checks separately:

```powershell
Set-Location .\edge
pnpm check

Set-Location ..\icosionweb
pnpm build

Set-Location ..\icosionadmin
pnpm check
```

If the local package manager blocks install scripts, use the already-installed TypeScript, Vitest, and Vite binaries for source validation rather than changing dependency approval policy in an unrelated cleanup.

## Publication safety

A normal build is local and fail-closed. It may create temporary files and local disposable databases, but it must not apply remote migrations, upload an authoring package, publish a catalog, deploy a Worker or Pages site, or mutate production. Those actions require an explicit deployment review using the current Worker and Pages version IDs and the target D1 schema version.

The current Edge code expects admin schema version `11`. Migration `edge/migrations-admin/0011_question_revision_history.sql` must be applied and verified before a schema-11 Edge deployment is considered compatible; no remote staging or production mutation is implied by these local compiler commands.
