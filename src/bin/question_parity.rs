use std::{env, fs, io::{self, Write}};

use icosion::domain::{answers::normalize_answer_contract, question::{ResponseType, SourceSnapshot, question_identity}};
use serde_json::{Value, json};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let input = env::args().nth(1).ok_or("usage: question_parity <source.json>")?;
    let source = fs::read_to_string(input)?;
    let snapshot = SourceSnapshot::parse(&source)?;
    let decoded: Value = serde_json::from_str(&source)?;
    let collections = decoded.as_array().ok_or("source root must be an array of collections")?;
    let mut rows = Vec::with_capacity(snapshot.question_count());

    for (collection_index, collection) in collections.iter().enumerate() {
        let data = collection.get("data").and_then(Value::as_object).ok_or("collection data must be an object")?;
        let questions = data.get("questions").and_then(Value::as_array).ok_or("collection questions must be an array")?;
        for (ordinal, question) in questions.iter().enumerate() {
            if !question.is_object() { continue; }
            let external_id = question.get("id").ok_or("question missing id")?;
            let source_key = question_identity("icosion-legacy-algiers", external_id)?.to_string();
            let response_type = question.get("type").and_then(Value::as_str).and_then(ResponseType::from_source).map(|kind| kind.as_code());
            let case_key = ["masterId","masterID","clinicalCaseSourceKey","clinical_case_source_key","Cas","cas"].iter().find_map(|key| question.get(*key).and_then(|v| match v { Value::String(s) if !s.trim().is_empty() => Some(s.trim().to_owned()), Value::Number(n) => Some(n.to_string()), _ => None }));
            let position = question.get("casClinik").and_then(Value::as_str).and_then(parse_position).map(|(position,total)| json!({"position":position,"total":total}));
            let mut answer = serde_json::to_value(normalize_answer_contract(question))?;
            if let Some(fields) = answer.as_object_mut() { fields.remove("quarantine_reason"); }
            rows.push(json!({
                "questionSourceKey": source_key,
                "externalQuestionId": external_id,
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
        let _ = collection_index;
    }
    let output = json!({"totalOccurrences": rows.len(), "rows": rows});
    serde_json::to_writer_pretty(io::stdout().lock(), &output)?;
    io::stdout().write_all(b"\n")?;
    Ok(())
}

fn parse_position(value: &str) -> Option<(u32, Option<u32>)> {
    let compact = value.trim();
    if let Some((position,total)) = compact.split_once("/") {
        let position = position.trim().parse().ok()?;
        let total = total.trim().parse().ok()?;
        return Some((position,Some(total)));
    }
    compact.parse().ok().map(|position| (position,None))
}