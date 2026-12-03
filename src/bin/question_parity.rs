use std::{
    env, fs,
    io::{self, Write},
};

use icosion::domain::{
    answers::normalize_answer_contract,
    question::{ResponseType, SourceSnapshot, question_identity},
};
use serde_json::{Value, json};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let inputs: Vec<String> = env::args().skip(1).collect();
    if inputs.is_empty() {
        return Err("usage: question_parity <source.json> [<source.json> ...]".into());
    }

    let mut rows = Vec::new();
    let mut source_files = Vec::with_capacity(inputs.len());

    for (source_file_index, input) in inputs.iter().enumerate() {
        let source = fs::read_to_string(input)?;
        // Parse once into the domain model. This avoids holding both a raw JSON
        // tree and a second typed copy of the large Algiers corpus in memory.
        let snapshot = SourceSnapshot::parse(&source)?;
        let file_start = rows.len();

        for (collection_index, collection) in snapshot.collections.iter().enumerate() {
            for (ordinal, question) in collection.data.questions.iter().enumerate() {
                let external_id = &question.id;
                let source_key =
                    question_identity("icosion-legacy-algiers", external_id)?.to_string();
                let response_type =
                    response_type_code(question.source_type.as_deref(), question.extra.get("Type"));
                let case_key = question
                    .clinical_case_source_id()
                    .and_then(value_as_source_key);
                let position = question
                    .parsed_case_position()
                    .map(|value| json!({"position": value.position, "total": value.total}));
                let raw_question = serde_json::to_value(question)?;
                let mut answer = serde_json::to_value(normalize_answer_contract(&raw_question))?;
                if let Some(fields) = answer.as_object_mut() {
                    fields.remove("quarantine_reason");
                }

                rows.push(json!({
                    "sourceFileIndex": source_file_index,
                    "sourceFile": input,
                    "questionSourceKey": source_key,
                    "externalQuestionId": external_id,
                    "collectionIndex": collection_index,
                    "collectionSourceId": collection.id,
                    "collectionName": collection.name,
                    "sourceOrdinal": ordinal,
                    "responseType": response_type,
                    "language": question.language,
                    "clinicalCaseSourceKey": case_key,
                    "casePosition": position,
                    "answerContract": answer
                }));
            }
        }

        let emitted = rows.len() - file_start;
        if emitted != snapshot.question_count() {
            return Err(format!(
                "source occurrence mismatch for {input}: emitted {emitted}, snapshot {}",
                snapshot.question_count()
            )
            .into());
        }
        source_files.push(json!({
            "index": source_file_index,
            "path": input,
            "questionOccurrences": emitted
        }));
    }

    let output = json!({
        "totalOccurrences": rows.len(),
        "sourceFiles": source_files,
        "rows": rows
    });
    serde_json::to_writer_pretty(io::stdout().lock(), &output)?;
    io::stdout().write_all(b"\n")?;
    Ok(())
}

fn value_as_source_key(value: &Value) -> Option<String> {
    match value {
        Value::String(text) if !text.trim().is_empty() => Some(text.trim().to_owned()),
        Value::Number(number) => Some(number.to_string()),
        _ => None,
    }
}


fn response_type_code(
    source_type: Option<&str>,
    legacy_type: Option<&Value>,
) -> Option<&'static str> {
    // Match Python's `question.get("type") or question.get("Type")` fallback:
    // an empty primary type must not mask a populated legacy field.
    source_type
        .filter(|value| !value.is_empty())
        .or_else(|| legacy_type.and_then(Value::as_str))
        .and_then(ResponseType::from_source)
        .map(|kind| kind.as_code())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn falls_back_to_legacy_type_when_primary_type_is_empty() {
        assert_eq!(
            response_type_code(Some(""), Some(&json!("QCM"))),
            Some("mcq")
        );
    }

    #[test]
    fn keeps_a_nonempty_primary_type_over_legacy_type() {
        assert_eq!(
            response_type_code(Some("QCS"), Some(&json!("QCM"))),
            Some("scq")
        );
    }
}
