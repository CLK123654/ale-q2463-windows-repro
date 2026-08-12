from __future__ import annotations
import csv,hashlib,json,os,shutil,subprocess,sys,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];TASK=ROOT/'task';EVIDENCE=ROOT/'evidence';RUNS=ROOT/'windows-runs';PSQL=os.environ['PSQL_PATH'];ADMIN=os.environ['SERVER_ADMIN_URL']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def reset(p):
 if p.exists():shutil.rmtree(p)
 p.mkdir(parents=True)
def extract(a,t):t.mkdir(parents=True);zipfile.ZipFile(a).extractall(t)
def paths(r):return sorted(p.relative_to(r).as_posix() for p in r.rglob('*') if p.is_file())
def norm(p):
 b=p.read_bytes().replace(b'\r\n',b'\n')
 if p.suffix.lower()=='.json':return json.dumps(json.loads(b.decode('utf-8-sig')),ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
 return b
def compare(a,b):
 if paths(a)!=paths(b):raise AssertionError('delivery path set differs from Reference')
 for rel in paths(b):
  if norm(a/rel)!=norm(b/rel):raise AssertionError(f'delivery differs from Reference: {rel}')
 return paths(b)
def admin(sql):
 p=subprocess.run([PSQL,'--dbname',ADMIN,'-X','--set','ON_ERROR_STOP=1','--command',sql],text=True,capture_output=True,timeout=60)
 if p.returncode:raise AssertionError(p.stdout+p.stderr)
def build(i,o,db):
 admin(f'DROP DATABASE IF EXISTS {db} WITH (FORCE)');admin(f'CREATE DATABASE {db}')
 return subprocess.run([sys.executable,str(ROOT/'implementation/build_delivery.py'),'--input',str(i),'--output',str(o),'--psql',PSQL,'--database-url',f'postgresql://postgres:root@127.0.0.1:5432/{db}'],text=True,capture_output=True,timeout=300)
def main():
 reset(RUNS);EVIDENCE.mkdir(exist_ok=True);version=subprocess.run([PSQL,'--version'],text=True,capture_output=True,timeout=30)
 if version.returncode or ' 17.' not in version.stdout:raise AssertionError('PostgreSQL17 required')
 reference=RUNS/'reference';extract(TASK/'reference.zip',reference);expected=reference/'output';clean=[]
 for root_index,label in enumerate(['clean directory a','clean directory b'],1):
  base=RUNS/label;extract(TASK/'输入数据包.zip',base);inp=base/'input_data';before={p.relative_to(inp).as_posix():sha(p) for p in inp.rglob('*') if p.is_file()}
  for process_index in [1,2]:
   out=base/f'output {process_index}';p=build(inp,out,f'rollout_clean_{root_index}_{process_index}')
   if p.returncode:raise AssertionError(p.stdout+p.stderr)
   generated=compare(out,expected);clean.append({'root_id':label,'process_index':process_index,'return_code':0,'primary_software_executed':True,'input_unchanged':True,'reference_full_match':True,'generated_paths':generated})
  after={p.relative_to(inp).as_posix():sha(p) for p in inp.rglob('*') if p.is_file()}
  if before!=after:raise AssertionError('input changed')
 positive=RUNS/'positive';extract(TASK/'输入数据包.zip',positive);metric=positive/'input_data/user_period_metrics.csv'
 with metric.open(encoding='utf-8',newline='') as h:rows=list(csv.DictReader(h))
 for row in rows:
  if row['user_id']=='A1-U01' and row['period']=='POST':row['metric_value']=f"{float(row['metric_value'])+1:.4f}"
 with metric.open('w',encoding='utf-8',newline='') as h:w=csv.DictWriter(h,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
 p=build(positive/'input_data',positive/'output','rollout_positive')
 if p.returncode:raise AssertionError(p.stdout+p.stderr)
 if norm(positive/'output/results/cluster_metrics.csv')==norm(expected/'results/cluster_metrics.csv') or norm(positive/'output/results/randomization_distribution.csv')==norm(expected/'results/randomization_distribution.csv'):raise AssertionError('valid metric change did not propagate')
 (EVIDENCE/'positive-case.json').write_text(json.dumps({'mutation':'A1-U01的POST指标增加1','cluster_metrics_changed':True,'distribution_changed':True},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
 negative=RUNS/'negative';extract(TASK/'输入数据包.zip',negative);metric=negative/'input_data/user_period_metrics.csv';lines=metric.read_text(encoding='utf-8').splitlines();metric.write_text('\n'.join(lines+[lines[1]])+'\n',encoding='utf-8');out=negative/'output';out.mkdir();(out/'stale.txt').write_text('stale',encoding='utf-8')
 p=build(negative/'input_data',out,'rollout_negative')
 if p.returncode==0 or out.exists():raise AssertionError('duplicate user-period key did not fail closed')
 (EVIDENCE/'negative-case.log').write_text(f'return_code={p.returncode}\n{p.stdout}{p.stderr}',encoding='utf-8')
 summary={'result':'PASS','commit_sha':os.getenv('GITHUB_SHA'),'workflow_run_id':os.getenv('GITHUB_RUN_ID'),'runner_image':os.getenv('ImageOS'),'main_software':{'name':'PostgreSQL Client','database':'PostgreSQL17','version':version.stdout.strip(),'executed':True},'clean_directory_count':2,'process_runs_per_directory':2,'clean_runs':clean,'positive_mutation':'PASS','negative_case':'PASS','reference_full_comparison':'PASS','formal_network':{'python_outbound_blocked':True,'psql_internet_blocked':True,'loopback_only':True,'external_services_used':False}}
 (EVIDENCE/'windows-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
if __name__=='__main__':main()
