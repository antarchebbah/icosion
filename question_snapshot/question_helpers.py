from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from content_identity import (
    ContentIdentityRegistry,
    canonical_component,
    question_uuid,
)

LETTERS = list("ABCDEFGHIJ")

CANONICAL_RESPONSE_TYPES = frozenset({"mcq", "scq", "combination", "saq"})
RESPONSE_TYPE_ALIASES = {
    "qcm": "mcq",
    "mcq": "mcq",
    "multi": "mcq",
    "multiple": "mcq",
    "multiplechoice": "mcq",
    "multiplecorrectchoice": "mcq",
    "qcs": "scq",
    "sba": "scq",
    "scq": "scq",
    "single": "scq",
    "singlechoice": "scq",
    "singlebestanswer": "scq",
    "qroc": "saq",
    "saq": "saq",
    "short": "saq",
    "shortanswer": "saq",
    "combinaison": "combination",
    "combination": "combination",
}

_HTML_MARKUP_PATTERN = re.compile(
    r"</?[a-zA-Z][^>]*>|<!--[\s\S]*?-->|<!DOCTYPE[^>]*>",
    flags=re.IGNORECASE,
)
_MALFORMED_PARAGRAPH_PATTERN = re.compile(r"<>\s*p\s*>", re.IGNORECASE)


@dataclass
class Summary:
    source_rows: int
    duplicate_rows: int = 0
    quarantined_rows: int = 0
    content_version: int = 0
    categories: int = 0
    subcategories: int = 0
    clinical_cases: int = 0
    questions: int = 0
    options: int = 0
    choices: int = 0
    saq_answers: int = 0
    tags: int = 0
    exam_occurrences: int = 0
    media: int = 0

    def to_json(self) -> dict[str, int]:
        return {
            "sourceRows": self.source_rows,
            "duplicateRows": self.duplicate_rows,
            "quarantinedRows": self.quarantined_rows,
            "contentVersion": self.content_version,
            "categories": self.categories,
            "subcategories": self.subcategories,
            "clinicalCases": self.clinical_cases,
            "questions": self.questions,
            "options": self.options,
            "choices": self.choices,
            "saqAnswers": self.saq_answers,
            "tags": self.tags,
            "examOccurrences": self.exam_occurrences,
            "media": self.media,
        }


def extract_question_rows(decoded: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def add_question(
        item: dict[str, Any],
        quiz_name: str | None = None,
        bundle: dict[str, Any] | None = None,
        ordinal: int | None = None,
    ) -> None:
        row = dict(item)
        if quiz_name:
            row.setdefault("quizName", quiz_name)
        if bundle:
            if bundle.get("id"):
                row.setdefault("sourceBundleId", str(bundle["id"]))
            if bundle.get("name"):
                row.setdefault("sourceBundleName", str(bundle["name"]))
            if bundle.get("type") is not None:
                row.setdefault("sourceBundleType", str(bundle["type"]))
            if bundle.get("savedAt") is not None:
                row.setdefault("sourceBundleSavedAtMs", bundle["savedAt"])
            if bundle.get("questionsCount") is not None:
                row.setdefault("sourceBundleQuestionsCount", bundle["questionsCount"])
            if bundle.get("size") is not None:
                row.setdefault("sourceBundleSize", bundle["size"])
            if bundle.get("sourceAuthority"):
                row.setdefault("sourceAuthority", str(bundle["sourceAuthority"]))
            if bundle.get("taxonomyAuthority"):
                row.setdefault("taxonomyAuthority", str(bundle["taxonomyAuthority"]))
            if bundle.get("collectionAuthority"):
                row.setdefault(
                    "collectionAuthority",
                    str(bundle["collectionAuthority"]),
                )
        if ordinal is not None:
            row.setdefault("sourceBundleOrdinal", ordinal)
        rows.append(row)

    def add_envelope(envelope: dict[str, Any]) -> bool:
        data = envelope.get("data")
        if isinstance(data, dict) and isinstance(data.get("questions"), list):
            quiz_name = first_string(data, "name") or first_string(envelope, "name")
            for ordinal, item in enumerate(data["questions"]):
                if isinstance(item, dict):
                    add_question(item, quiz_name, envelope, ordinal)
            return True
        if isinstance(envelope.get("questions"), list):
            quiz_name = first_string(envelope, "quizName", "name")
            for ordinal, item in enumerate(envelope["questions"]):
                if isinstance(item, dict):
                    add_question(item, quiz_name, envelope, ordinal)
            return True
        return False

    if isinstance(decoded, list):
        for item in decoded:
            if isinstance(item, dict) and not add_envelope(item):
                add_question(item)
    elif isinstance(decoded, dict):
        add_envelope(decoded)
    return rows


def extract_options(row: dict[str, Any]) -> list[dict[str, Any]]:
    suggestions = row.get("suggestionsLocal") or row.get("suggestions")
    if isinstance(suggestions, list):
        result: list[dict[str, Any]] = []
        for index, item in enumerate(suggestions[: len(LETTERS)]):
            if not isinstance(item, dict):
                continue
            text = first_string(item, "text")
            if not text:
                continue
            result.append(
                {
                    "label": option_label(item.get("id"), index),
                    "text": text,
                    "explanation": first_string(item, "explanation"),
                    "isCorrect": item.get("isCorrect") in (True, 1, "true", "True"),
                }
            )
        return result
    return [
        {"label": letter, "text": text, "isCorrect": False}
        for letter in LETTERS
        if (text := first_string(row, letter, letter.lower()))
    ]


def question_source_key(row: dict[str, Any], index: int) -> str:
    registry = ContentIdentityRegistry()
    explicit = first_string(row, "id", "sourceId", "source_id")
    if not explicit:
        raise ValueError(
            f"Row {index} is missing required external question id "
            "(id/sourceId/source_id)."
        )
    return question_uuid(registry.source_authority, canonical_component(explicit))


def stable_id(prefix: str, value: str) -> str:
    digest = hashlib.sha1(f"{prefix}|{value}".encode("utf-8")).hexdigest()
    return f"{prefix}_{digest[:24]}"


def normalize_response_type(value: str | None) -> str | None:
    """Return one persisted response code, or ``None`` for unsupported input.

    This function deliberately has no default. Missing or builder-only values such
    as ``clinical_case`` are content-contract violations and must be quarantined by
    the compiler instead of being guessed as single-choice questions.
    """

    compact = re.sub(r"[^a-z0-9]", "", (value or "").strip().casefold())
    return RESPONSE_TYPE_ALIASES.get(compact)


def normalize_question_type(value: str | None) -> str | None:
    """Backward-compatible name for the canonical response-type normalizer."""

    return normalize_response_type(value)


def infer_correct(options: list[dict[str, Any]]) -> str | None:
    labels = [option["label"] for option in options if option.get("isCorrect")]
    return "".join(labels) if labels else None


def correct_letter_set(value: str | None) -> list[str]:
    return [match.group(0).upper() for match in re.finditer(r"[A-Ja-j]", value or "")]


def combination_list(value: Any) -> list[str]:
    result: list[str] = []
    for item in string_list(value):
        for part in re.split(r"[\s,;]+", item):
            normalized = normalize_combination(part)
            if normalized and normalized not in result:
                result.append(normalized)
    return result


def normalize_combination(value: str) -> str:
    return "".join(sorted(correct_letter_set(value)))


def option_label(value: Any, index: int) -> str:
    candidate = str(value or "").strip().upper()
    return candidate if re.match(r"^[A-J]$", candidate) else LETTERS[index]


class _MarkupCleaner(HTMLParser):
    _block_tags = {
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
    }
    _ignored_tags = {"script", "style"}

    def __init__(self, *, markdown: bool) -> None:
        super().__init__(convert_charrefs=True)
        self.markdown = markdown
        self.parts: list[str] = []
        self.ignored_depth = 0

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        tag = tag.casefold()
        if tag in self._ignored_tags:
            self.ignored_depth += 1
            return
        if self.ignored_depth:
            return
        if tag == "br" or tag in self._block_tags:
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in {"td", "th"} and self._current_line_has_text():
            self.parts.append(" | ")
        elif self.markdown and tag in {"b", "strong"}:
            self.parts.append("**")
        elif self.markdown and tag in {"i", "em"}:
            self.parts.append("*")
        elif tag == "img":
            alt = next((value for name, value in attrs if name == "alt"), None)
            if alt:
                self.parts.append(alt)

    def handle_startendtag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag in self._ignored_tags:
            self.ignored_depth = max(0, self.ignored_depth - 1)
            return
        if self.ignored_depth:
            return
        if tag in self._block_tags or tag == "li":
            self.parts.append("\n")
        elif self.markdown and tag in {"b", "strong"}:
            self.parts.append("**")
        elif self.markdown and tag in {"i", "em"}:
            self.parts.append("*")

    def handle_data(self, data: str) -> None:
        if not self.ignored_depth:
            self.parts.append(data)

    def _current_line_has_text(self) -> bool:
        current_line = "".join(self.parts).rsplit("\n", 1)[-1]
        return bool(current_line.strip(" |\t"))


def _clean_markup(text: str | None, *, markdown: bool) -> str | None:
    if not text:
        return text
    decoded = html.unescape(text)
    decoded = _MALFORMED_PARAGRAPH_PATTERN.sub("<p>", decoded)
    if not _contains_decoded_markup(decoded):
        return _normalize_cleaned_text(decoded, markdown=markdown)

    parser = _MarkupCleaner(markdown=markdown)
    parser.feed(decoded)
    parser.close()
    cleaned = "".join(parser.parts).replace("\xa0", " ")
    cleaned = re.sub(r"</?[a-zA-Z][^>]*>", "", cleaned)
    return _normalize_cleaned_text(cleaned, markdown=markdown)


def _normalize_cleaned_text(text: str, *, markdown: bool) -> str:
    cleaned = text.replace("\xa0", " ")
    if not markdown:
        cleaned = re.sub(r"\*\*|__|\*|_", "", cleaned)
    lines = [
        re.sub(r"[ \t]+", " ", line).strip().strip("|").strip()
        for line in cleaned.splitlines()
    ]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def clean_to_markdown(text: str | None) -> str | None:
    return _clean_markup(text, markdown=True)


def clean_to_pure_text(text: str | None) -> str | None:
    return _clean_markup(text, markdown=False)


def contains_html_markup(text: str | None) -> bool:
    if not text:
        return False
    decoded = html.unescape(text)
    return _contains_decoded_markup(decoded)


def _contains_decoded_markup(text: str) -> bool:
    return bool(
        _HTML_MARKUP_PATTERN.search(text)
        or _MALFORMED_PARAGRAPH_PATTERN.search(text)
    )


def clean_html_css(text: str | None) -> str | None:
    return clean_to_markdown(text)


def first_string(source: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = source.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            return string_list(json.loads(text))
        except json.JSONDecodeError:
            pass
    return [part.strip() for part in text.split(",") if part.strip()]


def int_value(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
