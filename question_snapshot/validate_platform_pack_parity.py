#!/usr/bin/env python3
"""Validate exact source-key/count parity between catalog packs and full pack."""
from __future__ import annotations
import argparse, hashlib, json, sqlite3
from pathlib import Path

p=argparse.ArgumentParser(allow_abbrev=False)
p.add_argument('--catalog',required=True); p.add_argument('--report-out',required=True)
a=p.parse_args(); catalog_path=Path(a.catalog).resolve(); root=catalog_path.parent
catalog=json.loads(catalog_path.read_text(encoding='utf-8'))
entries=catalog.get('packs');
if not isinstance(entries,list): raise SystemExit('catalog packs must be an array')
full_entry=next((x for x in entries if x.get('id')=='full'),None)
if full_entry is None: raise SystemExit('catalog has no full pack')
def db_path(entry): return root/Path(str(entry['databaseAsset'])).name
def keys(path):
 c=sqlite3.connect(f'{path.as_uri()}?mode=ro',uri=True)
 try: return {str(r[0]) for r in c.execute('SELECT source_key FROM questions')}
 finally: c.close()
full_keys=keys(db_path(full_entry)); union=set(); results=[]
for entry in entries:
 if entry.get('id')=='full': continue
 current=keys(db_path(entry)); declared=int(entry.get('questionCount',-1))
 if len(current)!=declared: raise SystemExit(f"{entry.get('id')} count mismatch: {len(current)} != {declared}")
 overlap=union.intersection(current)
 if overlap: raise SystemExit(f"duplicate sourceKey across packs: {entry.get('id')} ({len(overlap)})")
 union.update(current); results.append({'packId':entry['id'],'questionCount':len(current)})
missing=sorted(union-full_keys); extra=sorted(full_keys-union)
if missing or extra: raise SystemExit(f'full-pack parity failed: missing={len(missing)} extra={len(extra)}')
digest=hashlib.sha256(('\n'.join(sorted(full_keys))+'\n').encode()).hexdigest()
report={'schemaVersion':1,'catalog':str(catalog_path),'packs':results,'fullQuestionCount':len(full_keys),'sourceKeySetSha256':digest,'missing':0,'extra':0,'status':'passed'}
out=Path(a.report_out).resolve(); out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n',encoding='utf-8')
print(json.dumps(report,indent=2))
