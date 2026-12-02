use std::{env, fs, io::{self, Write}};
use serde_json::{Value, json};
use icosion::domain::question::{SourceSnapshot, question_identity, ResponseType};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let input = env::args().nth(1).ok_or("usage: question_parity <source.json>")?;
    let source = fs::read_to_string(input)?;
    let snapshot = SourceSnapshot::parse(&source)?;
    let mut rows = Vec::with_capacity(snapshot.question_count());
    for (collection, ordinal, question) in snapshot.question_occurrences() {
        let raw = fs::read_to_string(&env::args().nth(1).unwrap())?;
        let _ = raw;
        let source_key = question_identity("icosion-legacy-algiers", &question.id)?.to_string();
        let response_type = question.source_type.as_deref().and_then(ResponseType::from_source).map(|kind| kind.as_code());
        let case_key = question.clinical_case_source_id().and_then(|value| value.as_str().map(str::to_owned()).or_else(|| value.as_i64().map(|n| n.to_string())));
        let position = question.parsed_case_position().map(|p| json!({"position":p.position,"total":p.total}));
        rows.push(json!({
            "questionSourceKey":source_key,
            "externalQuestionId":question.id,
            "collectionSourceId":collection.id,
            "collectionName":collection.name,
            "sourceOrdinal":ordinal,
            "responseType":response_type,
            "language":question.language,
            "clinicalCaseSourceKey":case_key,
            "casePosition":position
        }));
    }
    let output = json!({"totalOccurrences":rows.len(),"rows":rows});
    let stdout = io::stdout();
    serde_json::to_writer_pretty(stdout.lock(), &output)?;
    io::stdout().write_all(b"\n")?;
    Ok(())
}