use serde::{Deserialize, Serialize};
use serde_json::Value;

/// Text fields emitted by the Python question compiler, retaining both the
/// learner-facing Markdown form and the search/index-friendly plain form.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct NormalizedQuestionText {
    pub question_markdown: Option<String>,
    pub question_plain: Option<String>,
    pub explanation_markdown: Option<String>,
    pub explanation_plain: Option<String>,
    /// Preserve the original translation relationship; never manufacture a
    /// translated string or assume translation is a scalar ID.
    pub translation: Option<Value>,
}

pub fn normalize_question_text(row: &Value) -> NormalizedQuestionText {
    let question = first_text(row, &["text", "question"]);
    let explanation = first_text(row, &["explanation"]);
    NormalizedQuestionText {
        question_markdown: clean_to_markdown(question.as_deref()),
        question_plain: clean_to_pure_text(question.as_deref()),
        explanation_markdown: clean_to_markdown(explanation.as_deref()),
        explanation_plain: clean_to_pure_text(explanation.as_deref()),
        translation: row
            .get("translation")
            .filter(|value| !value.is_null())
            .cloned(),
    }
}

fn first_text(row: &Value, keys: &[&str]) -> Option<String> {
    keys.iter().find_map(|key| {
        let value = row.get(*key)?;
        let text = match value {
            Value::String(text) => text.replace('\0', ""),
            Value::Number(number) => number.to_string(),
            _ => return None,
        };
        (!text.trim().is_empty()).then(|| text.trim().to_owned())
    })
}

const BLOCK_TAGS: &[&str] = &[
    "address",
    "article",
    "aside",
    "blockquote",
    "div",
    "figcaption",
    "figure",
    "footer",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "main",
    "nav",
    "p",
    "section",
    "tr",
];

/// Port of question_helpers._clean_markup. This small tokenizer intentionally
/// does not interpret arbitrary HTML attributes or execute embedded content.
pub fn clean_to_markdown(input: Option<&str>) -> Option<String> {
    clean_markup(input, true)
}

pub fn clean_to_pure_text(input: Option<&str>) -> Option<String> {
    clean_markup(input, false)
}

pub fn contains_html_markup(input: Option<&str>) -> bool {
    let Some(input) = input.filter(|text| !text.is_empty()) else {
        return false;
    };
    let decoded = html_escape::decode_html_entities(input);
    let normalized = decoded.as_ref();
    malformed_paragraph(normalized).is_some() || has_tag_markup(normalized)
}

fn clean_markup(input: Option<&str>, markdown: bool) -> Option<String> {
    let input = input?;
    if input.is_empty() {
        return Some(input.to_owned());
    }
    let decoded = html_escape::decode_html_entities(input);
    let malformed = malformed_paragraph(decoded.as_ref());
    let source = malformed.as_deref().unwrap_or(decoded.as_ref());
    let cleaned = if !has_tag_markup(source) {
        source.to_owned()
    } else {
        strip_markup(source, markdown)
    };
    Some(normalize_lines(&cleaned, markdown))
}

fn malformed_paragraph(input: &str) -> Option<String> {
    let lower = input.to_ascii_lowercase();
    let bytes = lower.as_bytes();
    let mut output = String::with_capacity(input.len());
    let mut cursor = 0;
    let mut changed = false;
    while cursor < bytes.len() {
        if bytes[cursor..].starts_with(b"<>") {
            let rest = &lower[cursor + 2..];
            let trimmed = rest.trim_start();
            if trimmed.starts_with("p") {
                let skip = rest.len() - trimmed.len();
                let after_p = &trimmed[1..];
                let whitespace = after_p.len() - after_p.trim_start().len();
                if after_p[whitespace..].starts_with('>') {
                    output.push_str("<p>");
                    cursor += 2 + skip + 1 + whitespace + 1;
                    changed = true;
                    continue;
                }
            }
        }
        let ch = input[cursor..]
            .chars()
            .next()
            .expect("valid UTF-8 boundary");
        output.push(ch);
        cursor += ch.len_utf8();
    }
    changed.then_some(output)
}

fn has_tag_markup(input: &str) -> bool {
    let bytes = input.as_bytes();
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'<' && index + 1 < bytes.len() {
            let next = bytes[index + 1];
            if next.is_ascii_alphabetic()
                || next == b'/' && bytes.get(index + 2).is_some_and(u8::is_ascii_alphabetic)
            {
                return true;
            }
            if bytes[index..].starts_with(b"<!--")
                || bytes[index..].starts_with(b"<!DOCTYPE")
                || bytes[index..].starts_with(b"<!doctype")
            {
                return true;
            }
        }
        index += 1;
    }
    false
}

fn strip_markup(input: &str, markdown: bool) -> String {
    let mut output = String::new();
    let mut cursor = 0;
    let mut ignored_depth = 0usize;
    while cursor < input.len() {
        if input[cursor..].starts_with("<!--") {
            if let Some(end) = input[cursor + 4..].find("-->") {
                cursor += 4 + end + 3;
                continue;
            }
        }
        if input[cursor..].starts_with('<') {
            if let Some(end) = input[cursor..].find('>') {
                let raw = &input[cursor + 1..cursor + end];
                let trimmed = raw.trim();
                let closing = trimmed.starts_with('/');
                let self_closing = trimmed.ends_with('/');
                let tag_body = trimmed.trim_start_matches('/').trim_end_matches('/').trim();
                let tag = tag_body
                    .split(|ch: char| ch.is_whitespace() || ch == '/')
                    .next()
                    .unwrap_or("")
                    .to_ascii_lowercase();
                let attrs = &tag_body[tag.len()..];
                if tag == "script" || tag == "style" {
                    if closing {
                        ignored_depth = ignored_depth.saturating_sub(1);
                    } else if !self_closing {
                        ignored_depth += 1;
                    }
                } else if ignored_depth == 0 {
                    if closing {
                        if BLOCK_TAGS.contains(&tag.as_str()) || tag == "li" {
                            output.push('\n');
                        } else if markdown && (tag == "b" || tag == "strong") {
                            output.push_str("**");
                        } else if markdown && (tag == "i" || tag == "em") {
                            output.push('*');
                        }
                    } else if tag == "br" || BLOCK_TAGS.contains(&tag.as_str()) {
                        output.push('\n');
                    } else if tag == "li" {
                        output.push_str("\n- ");
                    } else if tag == "td" || tag == "th" {
                        let current = output.rsplit('\n').next().unwrap_or("");
                        if !current
                            .trim_matches(|ch| ch == ' ' || ch == '|' || ch == '\t')
                            .is_empty()
                        {
                            output.push_str(" | ");
                        }
                    } else if markdown && (tag == "b" || tag == "strong") {
                        output.push_str("**");
                    } else if markdown && (tag == "i" || tag == "em") {
                        output.push('*');
                    } else if tag == "img" {
                        if let Some(alt) = attribute_value(attrs, "alt") {
                            output.push_str(&alt);
                        }
                    }
                }
                cursor += end + 1;
                continue;
            }
        }
        let ch = input[cursor..]
            .chars()
            .next()
            .expect("valid UTF-8 boundary");
        if ignored_depth == 0 {
            output.push(ch);
        }
        cursor += ch.len_utf8();
    }
    output.replace('\u{a0}', " ")
}

fn attribute_value(attrs: &str, wanted: &str) -> Option<String> {
    let lower = attrs.to_ascii_lowercase();
    let needle = format!("{wanted}=");
    let start = lower.find(&needle)? + needle.len();
    let rest = attrs[start..].trim_start();
    let first = rest.chars().next()?;
    if first == '"' || first == '\'' {
        let end = rest[1..].find(first)?;
        Some(rest[1..end + 1].to_owned())
    } else {
        Some(
            rest.split_whitespace()
                .next()?
                .trim_end_matches('/')
                .to_owned(),
        )
    }
}

fn normalize_lines(input: &str, markdown: bool) -> String {
    let mut cleaned = input.replace('\u{a0}', " ");
    if !markdown {
        cleaned = cleaned
            .replace("**", "")
            .replace("__", "")
            .replace('*', "")
            .replace('_', "");
    }
    let lines: Vec<String> = cleaned
        .lines()
        .map(|line| {
            let collapsed = line.split_whitespace().collect::<Vec<_>>().join(" ");
            collapsed.trim_matches('|').trim().to_owned()
        })
        .collect();
    let joined = lines.join("\n");
    let mut result = String::new();
    let mut newline_count = 0usize;
    for ch in joined.chars() {
        if ch == '\n' {
            newline_count += 1;
            if newline_count <= 2 {
                result.push(ch);
            }
        } else {
            newline_count = 0;
            result.push(ch);
        }
    }
    result.trim().to_owned()
}

#[cfg(test)]
mod tests {
    use super::{
        clean_to_markdown, clean_to_pure_text, contains_html_markup, normalize_question_text,
    };
    use serde_json::json;

    #[test]
    fn cleans_html_blocks_entities_and_inline_emphasis() {
        assert_eq!(
            clean_to_markdown(Some(
                "<p>Bonjour&nbsp;<strong>monde</strong></p><p>Deux</p>"
            ))
            .as_deref(),
            Some("Bonjour **monde**\n\nDeux")
        );
        assert_eq!(
            clean_to_pure_text(Some("<p><em>Bonjour</em> &amp; monde</p>")).as_deref(),
            Some("Bonjour & monde")
        );
    }

    #[test]
    fn ignores_script_and_style_and_preserves_image_alt() {
        assert_eq!(
            clean_to_markdown(Some(
                "<div>Avant<script>alert(1)</script><img alt='schéma'>Après</div>"
            ))
            .as_deref(),
            Some("AvantschémaAprès")
        );
    }

    #[test]
    fn preserves_translation_edge_without_inventing_text() {
        let row = json!({
            "text":"<p>Question</p>",
            "explanation":"<b>Explication</b>",
            "translation":{"id":"translated-id","language":"en"}
        });
        let normalized = normalize_question_text(&row);
        assert_eq!(normalized.question_markdown.as_deref(), Some("Question"));
        assert_eq!(normalized.explanation_plain.as_deref(), Some("Explication"));
        assert_eq!(normalized.translation, row.get("translation").cloned());
    }

    #[test]
    fn detects_markup_after_entity_decoding() {
        assert!(contains_html_markup(Some("&lt;p&gt;Question&lt;/p&gt;")));
        assert!(!contains_html_markup(Some("Question sans balises")));
    }
}
