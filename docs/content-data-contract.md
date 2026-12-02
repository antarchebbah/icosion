# Icosion question snapshot data contract

Last reviewed: 2026-08-03

Compiler version: **10.1.0**

Content schema: **10**

Exam parser: **3**

Manifest: **3**

## Durable identity

- A question uses its non-empty source `id`, `sourceId`, or `source_id`.
- A missing source question ID is a hard validation error. The compiler does
  not derive identity from editable question text or input position. Local
  SQLite integer IDs are never durable identities.
- University packs use frozen per-pack source, taxonomy, and collection
  authorities. Algiers retains its existing authorities. The same raw ID in
  two university authorities therefore produces two distinct durable UUIDs.
- Display labels are not identity. If one exact category ID has multiple source
  labels, auto taxonomy selects the most frequent label deterministically and
  retains the remaining labels as audit evidence only. Conflicting labels do
  not become global name aliases because that could silently misclassify later
  name-only rows.
- A temporary clinical-case ID may map to a stable source ID only through a
  reviewed `temporaryClinicalCaseIdAliases` entry backed by exact source
  evidence. This repairs a source linkage defect; it is not a general legacy
  identity fallback. Unmapped temporary IDs still fail the build.
- An occurrence fingerprint is the SHA-256 digest of the compact JSON array
  `[questionSourceKey, sourceCode, familyCode, examNumber, sessionKindCode,
  institutionCode, examYear]`. The raw tag is retained but is not part of
  normalized occurrence identity.

## Response types and builder formats

Persisted response codes are closed to `mcq`, `scq`, `combination`, and `saq`.
Source QCM maps to `mcq`, QCS/SBA to `scq`, QROC/SAQ to `saq`, and
combinaison to `combination`. `clinical_case` is a builder format and ordered
container, never a response type.

The compiler quarantines unsupported or missing types; choice questions with
fewer than two options; duplicate option labels; MCQs without a correct option;
SCQs without exactly one correct option; and combination questions without at
least two unique displayed choices and exactly one correct choice. QROC/SAQ
questions are always imported as learner self-graded prompts; accepted answers
and explanations are optional, and missing explanations do not invalidate the
row. The compiler never invents medical answers.

If one child violates a required contract, the whole clinical case is
quarantined. This preserves case sequence and prevents a valid-looking but
semantically incomplete vignette.

## Curriculum

Every imported question resolves to one category and one subcategory under it.
Algiers uses the reviewed
`data/algiers/algiers_curriculum_taxonomy.json`. Packs without a reviewed
taxonomy use deterministic auto taxonomy keyed by exact source category ID.
Auto taxonomy leaves `studyLevel` null; the learner UI displays those modules
under `Other`. It never guesses a study year from a filename, module name, or
exam year.

Canonical subcategory keys are category-qualified as
`<category-source-key>:<raw-subcategory-source-key>`, preventing a raw topic key
from belonging to two categories. Valid category-level content with neither a
topic key nor topic label uses `<category-source-key>:general`, displayed as
`General`. Unknown categories and incomplete topic metadata are quarantined.
Raw category/topic evidence is retained in quality diagnostics and
`subcategory_sources`.

## Exam provenance

Source is owned by each occurrence, not by the durable question: a legitimate
question may have both Externat and Résidanat occurrences. Algiers preserves
`externat_alger` and `residanat_alger`; other packs use
`externat_<pack_id>` and `residanat_<pack_id>`. A Batna, Blida, Oran, or other
university occurrence must never be relabeled as Alger or as the active pack.
When a raw tag explicitly names a different known university, the compiler
quarantines the owning question (and its case siblings when applicable) and
records the mismatch rather than rewriting its provenance. Families are `s`,
`emd`, `uei`, `uet`, `p`, `biologie`, `clinique`, and
`dossiers_cliniques`. Session codes are `regular`, `synthese`, and
`rattrapage`. Synthese is not a family. Confirmed EMD `2eme session` tags map to
`rattrapage`; an unproven generic `second` token is retained as
`manual_review`.

Raw ENSM means École Nationale de Santé Militaire and maps only to institution
code `ensm`; it is not aliased to University of Health Sciences. Missing
institution remains null. Optional missing metadata is `partial`; ambiguous or
malformed exam metadata is `manual_review`.

Externat families (`p`, `emd`, `s`, `uei`, `uet`) determine the active pack's
Externat source; residency families (`biologie`, `clinique`,
`dossiers_cliniques`) determine its Résidanat source. Family-null session tags
use an explicit unambiguous source tag only. Source-only tags compile to partial
occurrences so source filters remain truthful even when family/year are absent.

Reviewed legacy builds may require every imported question to have an exam
occurrence. A configured university pack may instead use
`--allow-missing-exam-occurrences`: otherwise valid questions without any exam
occurrence remain importable and are reported as warnings. Ambiguous occurrence
sources are still quarantined. The compiler never fabricates an exam occurrence
from the folder name.

## Deterministic publication

The compiler accepts repeatable `--input` files in an explicit order. Each
source path, SHA-256, row count, and load/empty status is recorded, together
with an aggregate input hash. Textually concatenating JSON arrays is not a
supported merge operation.

Differing normalized published revisions for one durable question ID fail by
default. Raw timestamps, editor state, and runtime-only fields are forensic
provenance, not revision selectors. Under the default policy, disagreements in
normalized taxonomy placement, clinical-case identity, exam occurrences, or
tags also fail instead of silently choosing a row. A pack may
explicitly declare `later-input-wins` when its natural source order forms a
reviewed correction overlay. In that mode, the last row in input/file order
owns the complete canonical row before taxonomy, case grouping, quarantine,
quality analysis, and import. Same-file category, clinical-case, exam
occurrence, or tag moves still fail closed because they look like accidental ID
collisions, not ordinary content revisions. The quality report retains every
revision or metadata override and its source evidence. Occurrence and tag union
is not inferred: the reviewed later row is authoritative for those fields too.
This is precedence chosen by the publisher, not an inference that timestamps
prove the later medical answer is correct.

For the Algiers pack, the publisher explicitly selects `later-input-wins` for the
required ordered inputs `algiers_quizzes1.json` followed by
`algiers_quizzes2.json`. Every platform build and parity check must use that same
policy and order.

The database contains no wall-clock build timestamp. Content timestamps are
null unless a fixed `--imported-at` or `SOURCE_DATE_EPOCH` is supplied. When a
fixed timestamp is supplied, manifest/report `generatedAt` metadata uses that
same value so release artifacts can be reproduced; otherwise human local builds
may record the current build time outside the SQLite database. Publication
requires schema/user-version 10, parser-version 3, a manifest schema
fingerprint using `sqlite-master-v1`, canonical response and lookup codes,
contiguous case positions, exact derived counts, FTS parity, all critical
indexes, `PRAGMA foreign_key_check` with zero rows, and
`PRAGMA quick_check = ok`.

The `--explanation-profile` compiler option selects the explanation payload
published into the immutable seed. The default is `full-explanation`, which
publishes all question and option explanations. `without-option-explanation` omits
`option_explanations`. `without-question-explanation` omits
`question_explanations`, their citations, and explanation media.
`without-all-explanation` omits every explanation table payload while keeping
questions, answer options, grading contracts, taxonomy, provenance, and source
audit data intact. The chosen profile is recorded in the seed manifest,
build summary, and data quality report.

## University pack publication

`data/packs.json` is the durable pack registry. It maps canonical pack IDs and
labels to source directories, identity authorities, taxonomy policy, and exam
occurrence policy. The release builder audits every immediate directory under
`data/`; an unregistered directory containing `*_quizzes*.json` is a hard
error, so a new university cannot be silently ignored. Within registered
directories it scans only immediate `*_quizzes*.json` files in deterministic
natural order.

Zero-byte, whitespace-only, and structurally empty files are skipped with an
audit warning. A university with zero usable rows is omitted from the runtime
catalog; the app must never offer a blank pack. A malformed non-empty source or
failed non-empty pack fails the whole publication.

`build_university_packs.py` builds every usable pack into a staging directory,
validates its SQLite database, hash, manifest, isolated build summary, and data
quality report, optionally merges the validated university packs into
`assets/database/packs/full_questions.db`, writes
`assets/database/packs/catalog.json`, then replaces only the managed
`assets/database/packs` directory. Old generated pack assets are removed only
after the complete new set validates. Source JSON and learner `user_data.db`
are never cleanup targets.

The full pack is a SQLite merge of already validated per-university outputs,
not a raw JSON recompile under one shared identity authority. This preserves
each source pack's question/category/case/source-quiz UUIDs. Each merged
question is also linked to an `institution` tag named
`university-pack-<pack_id>` so Flutter can separate questions by institute
inside the full database.

## Publication use cases and guarantees

| Use case | Command shape | Contract |
| --- | --- | --- |
| Release all packs | `build_university_packs.py --remove-legacy-seed` | Publishes every non-empty university plus `full_questions.db`, then removes the legacy root `questions.db` seed artifacts only after successful validation. |
| Trial all packs | `build_university_packs.py` | Publishes the same default pack set without deleting legacy root seed artifacts. |
| One university | `build_university_packs.py --pack-<id>-only` or `--packs-<id>-only` | Publishes exactly the selected non-empty university pack. Explicitly selecting an empty university fails closed. |
| Several universities | `build_university_packs.py --packs algiers,oran` | Publishes only the listed non-empty university packs. `--packs` is mutually exclusive with dynamic `--pack-<id>-only` flags. |
| Full pack only | `build_university_packs.py --packs-full-only` | Compiles all usable university packs in staging, merges them, and publishes only `full_questions.db` plus its catalog entry. |
| Universities without full | `build_university_packs.py --without-full-pack` | Publishes separate university packs only. This avoids the large merged database but removes the all-universities learner choice. |
| Explanation variant | Add `--without-options-explanation`, `--without-questions-explanation`, or `--without-all-explanation` | Applies the same compile-time explanation profile to every selected published database and records the profile in every manifest/report. |

Every publication is all-or-nothing for the managed
`assets/database/packs/` directory. A failed build or failed validation must
preserve the previously published pack set. The builder may use a Windows-safe
content replacement fallback when the destination directory itself is held
open, but the visible contract remains the same: the catalog and all referenced
databases, hashes, manifests, metadata, and reports move together.

The Flutter app consumes only the generated catalog and the assets it
references. It must not infer pack availability from source folders, stale
files, or database names outside `assets/database/packs/`. Switching packs
activates a different immutable content database; it is not a learner-data
reset and must not delete `user_data.db`.
