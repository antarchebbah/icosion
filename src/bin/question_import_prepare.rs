use std::{env, fs, process::ExitCode};

use icosion::domain::{
    question::{
        models::DuplicatePolicy,
        occurrence::{ALGIERS_SOURCE_IDENTITY_AUTHORITY, build_occurrence_ledger},
    },
    question_import_pipeline::prepare_algiers_question_import,
};
use serde_json::json;

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("question_import_prepare: {error}");
            ExitCode::FAILURE
        }
    }
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args = env::args().skip(1);
    let mut policy = DuplicatePolicy::RejectConflictingRevisions;
    let mut paths = Vec::new();

    for arg in args {
        if arg == "--later-input-wins" {
            policy = DuplicatePolicy::LaterInputWins;
        } else if arg == "--help" || arg == "-h" {
            print_usage();
            return Ok(());
        } else if arg.starts_with('-') {
            return Err(format!("unknown option: {arg}").into());
        } else {
            paths.push(arg);
        }
    }

    if paths.is_empty() {
        print_usage();
        return Err("at least one source JSON file is required".into());
    }

    let documents = paths
        .iter()
        .map(|path| Ok((path.clone(), fs::read_to_string(path)?)))
        .collect::<Result<Vec<_>, std::io::Error>>()?;

    let ledger = build_occurrence_ledger(&documents, ALGIERS_SOURCE_IDENTITY_AUTHORITY)?;
    let prepared = prepare_algiers_question_import(&documents, policy)?;
    let resolved = prepared
        .resolution
        .placements
        .iter()
        .filter(|placement| placement.is_some())
        .count();
    let quarantined = prepared.resolution.placements.len() - resolved;

    let output = json!({
        "status": if quarantined == 0 {
            "taxonomy_ready_not_import_approved"
        } else {
            "review_required"
        },
        "approvalScope": "taxonomy-only; this report does not establish Python content-quality, provenance, exam-occurrence, clinical-case cascade, or revision parity",
        "taxonomyAuthority": "algiers-medical-curriculum",
        "sourceIdentityAuthority": "icosion-legacy-algiers",
        "identityEpoch": 2,
        "questionRevisionAlgorithm": "question-revision-v3",
        "inputHash": prepared.input_hash,
        "duplicatePolicy": match policy {
            DuplicatePolicy::RejectConflictingRevisions => "reject-conflicting-revisions",
            DuplicatePolicy::LaterInputWins => "later-input-wins",
        },
        "sourceFiles": prepared.batch.inputs.iter().map(|input| json!({
            "sourcePath": input.source_path,
            "rowCount": input.row_count,
            "sha256": input.sha256
        })).collect::<Vec<_>>(),
        "totalSourceRows": ledger.occurrences.len(),
        "occurrenceLedger": {
            "preservedOccurrences": ledger.occurrences.len(),
            "uniqueQuestionIdentities": ledger.unique_question_identities,
            "repeatedOccurrences": ledger.repeated_occurrences,
            "sourceIdentityAuthority": ALGIERS_SOURCE_IDENTITY_AUTHORITY
        },
        "uniqueQuestions": prepared.batch.questions.len(),
        "duplicatesIgnored": prepared.batch.duplicate_count,
        "revisionsOverridden": prepared.batch.overridden_count,
        "taxonomyResolved": resolved,
        "taxonomyQuarantined": quarantined,
        "diagnostics": prepared.resolution.diagnostics.iter().map(|item| json!({
            "sourcePath": item.source_path,
            "rowIndex": item.row_index,
            "code": item.code,
            "message": item.message,
            "categorySourceId": item.category_source_id,
            "categoryLabel": item.category_label,
            "subcategorySourceId": item.subcategory_source_id,
            "subcategoryLabel": item.subcategory_label
        })).collect::<Vec<_>>()
    });

    println!("{}", serde_json::to_string_pretty(&output)?);
    Ok(())
}

fn print_usage() {
    eprintln!(
        "Usage: cargo run --bin question_import_prepare -- [--later-input-wins] <source.json> [<source.json> ...]\n\
         Prepares an Algiers import and reports taxonomy rows requiring review.\n\
         This command is read-only; it does not write to the application database."
    );
}
