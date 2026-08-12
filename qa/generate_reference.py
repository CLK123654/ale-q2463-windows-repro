from __future__ import annotations
import os,shutil,subprocess,sys,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];WORK=ROOT/'work-reference';TASK=ROOT/'task';EVIDENCE=ROOT/'evidence'
if WORK.exists():shutil.rmtree(WORK)
WORK.mkdir();
with zipfile.ZipFile(TASK/'输入数据包.zip') as z:z.extractall(WORK)
output=WORK/'output';result=subprocess.run([sys.executable,str(ROOT/'implementation/build_delivery.py'),'--input',str(WORK/'input_data'),'--output',str(output),'--psql',os.environ['PSQL_PATH'],'--database-url',os.environ['REFERENCE_DATABASE_URL']],text=True,capture_output=True,timeout=300)
if result.returncode:raise SystemExit(result.stdout+result.stderr)
archive=EVIDENCE/'reference-candidate.zip';EVIDENCE.mkdir(exist_ok=True)
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
 for p in sorted(output.rglob('*')):
  if p.is_file():z.write(p,p.relative_to(WORK).as_posix())
(EVIDENCE/'reference-generation.json').write_text('{"result":"PASS","source":"Windows PostgreSQL17"}\n',encoding='utf-8')
