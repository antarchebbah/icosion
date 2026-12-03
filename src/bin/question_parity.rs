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
        let snapshot = SourceSnapshot::parse(&source)?;
        let decoded: Value = serde_json::from_str(&source)?;
        let collections = decoded
            .as_array()
            .ok_or("source root must be an array of collections")?;
        let file_start = rows.len();

        for (collection_index, collection) in collections.iter().enumerate() {
            let data = collection
                .get("data")
                .and_then(Value::as_object)
                .ok_or("collection data must be an object")?;
            let questions = data
                .get("questions")
                .and_then(Value::as_array)
                .ok_or("collection questions must be an array")?;

            for (ordinal, question) in questions.iter().enumerate() {
                if !question.is_object() {
                    continue;
                }
                let external_id = question.get("id").ok_or("question missing id")?;
                let source_key =
                    question_identity("icosion-legacy-algiers", external_id)?.to_string();
                let response_type = question
                    .get("type")
                    .and_then(Value::as_str)
                    .and_then(ResponseType::from_source)
                    .map(|kind| kind.as_code());
                let case_key = [
                    "masterId",
                    "masterID",
                    "clinicalCaseSourceKey",
                    "clinical_case_source_key",
                    "Cas",
                    "cas",
                ]
                .iter()
                .find_map(|key| {
                    question.get(*key).and_then(|value| match value {
                        Value::String(text) if !text.trim().is_empty() => {
                            Some(text.trim().to_owned())
                        }
                        Value::Number(number) => Some(number.to_string()),
                        _ => None,
                    })
                });
                let position = question
                    .get("casClinik")
                    .and_then(Value::as_str)
                    .and_then(parse_position)
                    .map(|(position, total)| json!({"position": position, "total": total}));
                let mut answer = serde_json::to_value(normalize_answer_contract(question))?;
                if let Some(fields) = answer.as_object_mut() {
                    fields.remove("quarantine_reason");
                }
                rows.push(json!({
                    "sourceFileIndex": source_file_index,
                    "sourceFile": input,
                    "questionSourceKey": source_key,
                    "externalQuestionId": external_id,
                    "collectionIndex": collection_index,
                    "collectionSourceId": collection.get("id"),
                    "collectionName": collection.get("name"),
                    "sourceOrdinal": ordinal,
                    "responseType": response_type,
                    "language": question.get("language"),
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
    io::stdout().write_all(b"\\n")?;
    Ok(())
}

fn parse_position(value: &str) -> Option<(u32, Option<u32>)> {
    let compact = value.trim();
    if compact.is_empty() {
        return None;
    }
    if compact.bytes().all(|byte| byte.is_ascii_digit()) {
        return compact.parse().ok().map(|position| (position, None));
    }
    let bytes = compact.as_bytes();
    let start = bytes.iter().position(u8::is_ascii_digit)?;
    let end = bytes[start..]
        .iter()
        .position(|byte| !byte.is_ascii_digit())
        .map(|offset| start + offset)
        .unwrap_or(bytes.len());
    let position = compact[start..end].parse().ok()?;
    let rest = compact[end..].trim_start();
    let total = if let Some(after_slash) = rest.strip_prefix('/') {
        let digits = after_slash.trim_start();
        let length = digits.bytes().take_while(u8::is_ascii_digit).count();
        if length == 0 {
            return None;
        }
        Some(digits[..length].parse().ok()?)
    } else {
        None
    };
    if total.is_some() {
        Some((position, total))
    } else {
        None
    }
}
