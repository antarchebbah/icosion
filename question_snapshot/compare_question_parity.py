#!/usr/bin/env python3
"""Compare the Rust question_parity projection with the Python import contract.

Build the Rust projection first, then run:
  cargo run --locked --bin question_parity -- input1.json input2.json > rust-parity.json
  python question_snapshot/compare_question_parity.py --rust-output rust-parity.json input1.json input2.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from content_identity import question_uuid
from import_questions_db_to_flutter import _normalized_answer_contract
from question_helpers import normalize_question_type


def _source_key(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _case_key(question: dict[str, Any]) -> str | None:
    for key in (
        "masterId",
        "masterID",
        "clinicalCaseSourceKey",
        "clinical_case_source_key",
        "Cas",
        "cas",
    ):
        value = _source_key(question.get(key))
        if value is not None:
            return value
    return None


def _case_position(value: Any) -> dict[str, int | None] | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.isascii() and raw.isdigit():
        return {"position": int(raw), "total": None}
    start = next((i for i, char in enumerate(raw) if char.isascii() and char.isdigit()), None)
    if start is None:
        return None
    end = start
    while end < len(raw) and raw[end].isascii() and raw[end].isdigit():
        end += 1
    rest = raw[end:].lstrip()
    if not rest.startswith("/"):
        return None
    digits = rest[1:].lstrip()
    length = 0
    while length < len(digits) and digits[length].isascii() and digits[length].isdigit():
        length += 1
    if length == 0:
        return None
    return {"position": int(raw[start:end]), "total": int(digits[:length])}


def _answer_contract(question: dict[str, Any]) -> dict[str, Any]:
    contract = _normalized_answer_contract(question)
    return {
        "response_type": contract.response_type,
        "options": [
            {
                "label": option.get("label"),
                "text": option.get("text"),
                "explanation": option.get("explanation"),
                "is_correct": bool(option.get("isCorrect")),
            }
            for option in contract.options
        ],
        "correct_option_labels": sorted(contract.correct_option_labels),
        "combination_choices": list(contract.combination_choices),
        "saq_answers": list(contract.saq_answers),
        "saq_grading_criteria": question.get("qrocGradingCriteria")
        if isinstance(question.get("qrocGradingCriteria"), str)
        and question["qrocGradingCriteria"].strip()
        else None,
        "reclassified_scq": contract.reclassified_scq,
    }


def _python_projection(paths: list[str]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    source_files: list[dict[str, Any]] = []
    for file_index, input_path in enumerate(paths):
        decoded = json.loads(Path(input_path).read_text(encoding="utf-8-sig"))
        if not isinstance(decoded, list):
            raise ValueError(f"{input_path}: source root must be an array of collections")
        start = len(rows)
        for collection_index, collection in enumerate(decoded):
            if not isinstance(collection, dict):
                raise ValueError(f"{input_path}: collection {collection_index} is not an object")
            data = collection.get("data")
            if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
                raise ValueError(
                    f"{input_path}: collection {collection_index} has no data.questions array"
                )
            for ordinal, question in enumerate(data["questions"]):
                if not isinstance(question, dict):
                    continue
                external_id = question.get("id")
                if external_id is None:
                    raise ValueError(
                        f"{input_path}: collection {collection_index} question {ordinal} has no id"
                    )
                rows.append(
                    {
                        "sourceFileIndex": file_index,
                        "sourceFile": input_path,
                        "questionSourceKey": question_uuid(
                            "icosion-legacy-algiers", external_id
                        ),
                        "externalQuestionId": external_id,
                        "collectionIndex": collection_index,
                        "collectionSourceId": collection.get("id"),
                        "collectionName": collection.get("name"),
                        "sourceOrdinal": ordinal,
                        "responseType": normalize_question_type(
                            question.get("type") or question.get("Type")
                        ),
                        "language": question.get("language"),
                        "clinicalCaseSourceKey": _case_key(question),
                        "casePosition": _case_position(question.get("casClinik")),
                        "answerContract": _answer_contract(question),
                    }
                )
        source_files.append(
            {
                "index": file_index,
                "path": input_path,
                "questionOccurrences": len(rows) - start,
            }
        )
    return {
        "totalOccurrences": len(rows),
        "sourceFiles": source_files,
        "rows": rows,
    }


def _differences(expected: Any, actual: Any, path: str = "$") -> list[str]:
    if type(expected) is not type(actual):
        return [f"{path}: Python={expected!r}, Rust={actual!r}"]
    if isinstance(expected, dict):
        result: list[str] = []
        for key in sorted(set(expected) | set(actual)):
            if key not in expected:
                result.append(f"{path}.{key}: unexpected Rust value {actual[key]!r}")
            elif key not in actual:
                result.append(f"{path}.{key}: missing from Rust output")
            else:
                result.extend(_differences(expected[key], actual[key], f"{path}.{key}"))
            if len(result) >= 50:
                break
        return result
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return [f"{path}: Python length={len(expected)}, Rust length={len(actual)}"]
        result = []
        for index, (left, right) in enumerate(zip(expected, actual)):
            result.extend(_differences(left, right, f"{path}[{index}]"))
            if len(result) >= 50:
                break
        return result
    return [] if expected == actual else [f"{path}: Python={expected!r}, Rust={actual!r}"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust-output", required=True, help="JSON emitted by question_parity")
    parser.add_argument("inputs", nargs="+", help="Ordered source JSON files")
    args = parser.parse_args()

    try:
        expected = _python_projection(args.inputs)
        actual = json.loads(Path(args.rust_output).read_text(encoding="utf-8"))
        differences = _differences(expected, actual)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"parity comparison failed: {error}", file=sys.stderr)
        return 2

    if differences:
        print(
            json.dumps(
                {
                    "status": "mismatch",
                    "questionOccurrences": expected["totalOccurrences"],
                    "differencesShown": len(differences),
                    "differences": differences,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    print(
        json.dumps(
            {
                "status": "match",
                "questionOccurrences": expected["totalOccurrences"],
                "sourceFiles": expected["sourceFiles"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
