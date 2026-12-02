#!/usr/bin/env python3
"""Compare the Rust question identity/provenance projection with Python goldens."""
from __future__ import annotations
import argparse, json, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "question_snapshot"
sys.path.insert(0, str(SNAPSHOT))
from content_identity import question_uuid
from question_helpers import normalize_response_type
import re

def parse_position(value):
    if not isinstance(value, str): return None
    match = re.search(r"(\d+)\s*/\s*(\d+)", value)
    if match: return {"position": int(match.group(1)), "total": int(match.group(2))}
    if value.strip().isdigit(): return {"position": int(value.strip()), "total": None}
    return None

def python_projection(decoded):
    rows = []
    for collection in decoded:
        data = collection.get("data") or {}
        for ordinal, q in enumerate(data.get("questions") or []):
            if not isinstance(q, dict): continue
            external_id = q.get("id")
            if external_id is None: raise ValueError("question missing id")
            raw_case = next((q.get(k) for k in ("masterId","masterID","clinicalCaseSourceKey","clinical_case_source_key","Cas","cas") if q.get(k) is not None and str(q.get(k)).strip()), None)
            rows.append({
                "questionSourceKey": question_uuid("icosion-legacy-algiers", external_id),
                "externalQuestionId": external_id,
                "collectionSourceId": collection.get("id"),
                "collectionName": collection.get("name"),
                "sourceOrdinal": ordinal,
                "responseType": normalize_response_type(q.get("type")),
                "language": q.get("language"),
                "clinicalCaseSourceKey": str(raw_case).strip() if raw_case is not None else None,
                "casePosition": parse_position(q.get("casClinik"))
            })
    return {"totalOccurrences":len(rows),"rows":rows}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--cargo", default="cargo")
    args=parser.parse_args()
    decoded=json.loads(args.input.read_text(encoding="utf-8"))
    expected=python_projection(decoded)
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w", encoding="utf-8") as f:
        expected_path=Path(f.name); json.dump(expected,f,ensure_ascii=False)
    try:
        run=subprocess.run([args.cargo,"run","--quiet","--bin","question_parity","--",str(args.input)],cwd=ROOT,text=True,capture_output=True)
        if run.returncode: raise RuntimeError(run.stderr)
        actual=json.loads(run.stdout)
    finally: expected_path.unlink(missing_ok=True)
    diffs=[]
    if actual.get("totalOccurrences") != expected["totalOccurrences"] or len(actual.get("rows", [])) != len(expected["rows"]): diffs.append({"field":"totalOccurrences","expected":expected["totalOccurrences"],"actual":actual.get("totalOccurrences"),"actualRows":len(actual.get("rows", []))})
    for i,(want,got) in enumerate(zip(expected["rows"],actual.get("rows",[]))):
        for key,value in want.items():
            if got.get(key) != value: diffs.append({"row":i,"questionId":want["externalQuestionId"],"field":key,"expected":value,"actual":got.get(key)})
    report={"status":"passed" if not diffs else "failed","expectedOccurrences":expected["totalOccurrences"],"actualOccurrences":actual.get("totalOccurrences"),"differenceCount":len(diffs),"differences":diffs[:500]}
    encoded=json.dumps(report,ensure_ascii=False,indent=2)
    if args.report: args.report.write_text(encoded+"\n",encoding="utf-8")
    print(encoded)
    return 0 if not diffs else 1
if __name__=="__main__": raise SystemExit(main())