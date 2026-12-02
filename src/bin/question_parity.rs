use std::{env, fs, io::{self, Write}};

use icosion::domain::question::{ResponseType, SourceSnapshot, question_identity};
use serde_json::json;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let input = env::args()
        .nth(1)
        .ok_or("usage: question_parity <source.json>")?;
    let source = fs::read_to_string(input)?;
    let snapshot = SourceSnapshot::parse(&source)?;
    let mut rows = Vec::with_capacity(snapshot.question_count());

    for (collection, ordinal, question) in snapshot.question_occurrences() {
        let source_key =
            question_identity("icosion-legacy-algiers", &question.id)?.to_string();
        let response_type = question
            .source_type
            .as_deref()
            .and_then(ResponseType::from_source)
            .map(|kind| kind.as_code());
        let case_key = question.clinical_case_source_id().and_then(|value| {
            value
                .as_str()
                .map(str::to_owned)
                .or_else(|| value.as_i64().map(|number| number.to_string()))
        });
        let position = question
            .parsed_case_position()
            .map(|parsed| json!({"position": parsed.position, "total": parsed.total}));

        rows.push(json!({
            "questionSourceKey": source_key,
            "externalQuestionId": &question.id,
            "collectionSourceId": &collection.id,
            "collectionName": &collection.name,
            "sourceOrdinal": ordinal,
            "responseType": response_type,
            "language": &question.language,
            "clinicalCaseSourceKey": case_key,
            "casePosition": position
        }));
    }

    let output = json!({"totalOccurrences": rows.len(), "rows": rows});
    let stdout = io::stdout();
    serde_json::to_writer_pretty(stdout.lock(), &output)?;
    io::stdout().write_all(b"\n")?;
    Ok(())
}
