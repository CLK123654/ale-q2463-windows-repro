from __future__ import annotations
import argparse,atexit,csv,json,shutil,subprocess
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parent
REQUIRED={'README.txt','analysis_brief.json','cluster_assignment.csv','release_question.md','user_period_metrics.csv'}
def command(psql,url):return [psql,'--dbname',url,'-X','--set','ON_ERROR_STOP=1']
def run(args,stdin=None):
 result=subprocess.run(args,input=stdin,text=True,capture_output=True,timeout=300)
 if result.returncode:raise RuntimeError(result.stdout+result.stderr)
 return result
def read_csv(path):
 with path.open(encoding='utf-8-sig',newline='') as h:return list(csv.DictReader(h))
def lit(value):return "'"+str(value).replace("'","''")+"'"
def export(psql,url,query,path):
 result=run(command(psql,url)+['--quiet','--command',f'COPY ({query}) TO STDOUT WITH(FORMAT CSV,HEADER TRUE)'])
 path.write_text(result.stdout,encoding='utf-8',newline='')
def scalar(psql,url,query):return run(command(psql,url)+['--tuples-only','--no-align','--command',query]).stdout.strip()
def main():
 p=argparse.ArgumentParser();p.add_argument('--input',required=True);p.add_argument('--output',required=True);p.add_argument('--psql',required=True);p.add_argument('--database-url',required=True);a=p.parse_args()
 input_root=Path(a.input).resolve();output=Path(a.output).resolve()
 if output.exists():shutil.rmtree(output)
 done={'ok':False}
 def cleanup():
  if not done['ok'] and output.exists():shutil.rmtree(output)
 atexit.register(cleanup)
 present={p.relative_to(input_root).as_posix() for p in input_root.rglob('*') if p.is_file()}
 if present!=REQUIRED:raise ValueError('灰度复核材料集合发生变化')
 brief=json.loads((input_root/'analysis_brief.json').read_text(encoding='utf-8'))
 assignments=read_csv(input_root/'cluster_assignment.csv');metrics=read_csv(input_root/'user_period_metrics.csv')
 if not assignments or set(assignments[0])!={'stratum','cluster_id','variant'}:raise ValueError('分配字段发生变化')
 if not metrics or set(metrics[0])!={'user_id','cluster_id','period','metric_value'}:raise ValueError('指标字段发生变化')
 cluster_ids=[r.get('cluster_id','') for r in assignments]
 if not cluster_ids or '' in cluster_ids or len(cluster_ids)!=len(set(cluster_ids)):raise ValueError('流量池业务键缺失或重复')
 metric_keys=[(r.get('user_id',''),r.get('period','')) for r in metrics]
 if not metric_keys or any(not all(k) for k in metric_keys) or len(metric_keys)!=len(set(metric_keys)):raise ValueError('用户期次业务键缺失或重复')
 expected_strata=brief['strata'];per_stratum=int(brief['clusters_per_stratum']);treated=int(brief['treated_clusters_per_stratum']);users=int(brief['users_per_cluster_period'])
 counts=Counter(r['stratum'] for r in assignments);treated_counts=Counter(r['stratum'] for r in assignments if r['variant']=='TREATMENT')
 if set(counts)!=set(expected_strata) or any(counts[s]!=per_stratum or treated_counts[s]!=treated for s in expected_strata):raise ValueError('分层分配与分析口径不一致')
 pair_counts=Counter((r['cluster_id'],r['period']) for r in metrics)
 user_clusters={u:{r['cluster_id'] for r in metrics if r['user_id']==u} for u in {r['user_id'] for r in metrics}}
 user_periods={u:{r['period'] for r in metrics if r['user_id']==u} for u in user_clusters}
 if any(len(v)!=1 for v in user_clusters.values()) or any(v!={'PRE','POST'} for v in user_periods.values()):raise ValueError('用户双期归属不闭合')
 if set(r['cluster_id'] for r in metrics)!=set(cluster_ids) or any(pair_counts[(c,p)]!=users for c in cluster_ids for p in ['PRE','POST']):raise ValueError('流量池双期记录不闭合')
 if any(float(r['metric_value'])<0 for r in metrics):raise ValueError('业务指标不能为负数')
 output.mkdir(parents=True);(output/'sql').mkdir();(output/'tools').mkdir();(output/'results').mkdir()
 shutil.copy2(ROOT/'solution.sql',output/'sql/solution.sql');shutil.copy2(Path(__file__).resolve(),output/'tools/build_delivery.py')
 statements=['DROP SCHEMA IF EXISTS rollout_review CASCADE;', (ROOT/'solution.sql').read_text(encoding='utf-8')]
 for r in assignments:statements.append(f"INSERT INTO rollout_review.cluster_assignment VALUES({lit(r['stratum'])},{lit(r['cluster_id'])},{lit(r['variant'])});")
 for r in metrics:statements.append(f"INSERT INTO rollout_review.user_period_metrics VALUES({lit(r['user_id'])},{lit(r['cluster_id'])},{lit(r['period'])},{float(r['metric_value']):.4f});")
 run(command(a.psql,a.database_url),stdin='BEGIN;\n'+'\n'.join(statements)+'\nCOMMIT;\n')
 export(a.psql,a.database_url,"SELECT stratum,cluster_id,variant,pre_n,post_n,round(pre_mean,9) AS pre_mean,round(post_mean,9) AS post_mean,round(adjusted_post::numeric,9) AS adjusted_post FROM rollout_review.cluster_adjusted ORDER BY stratum,cluster_id",output/'results/cluster_metrics.csv')
 export(a.psql,a.database_url,"SELECT stratum,control_clusters,treatment_clusters,round(raw_effect,9) AS raw_effect,round(adjusted_effect::numeric,9) AS adjusted_effect FROM rollout_review.stratum_effects ORDER BY stratum",output/'results/stratum_effects.csv')
 observed=scalar(a.psql,a.database_url,"SELECT overall_effect FROM rollout_review.assignment_distribution WHERE is_observed")
 export(a.psql,a.database_url,f"SELECT assignment_id,round(overall_effect::numeric,9) AS overall_effect,is_observed,(abs(overall_effect)>=abs(({observed})::numeric)) AS as_or_more_extreme FROM rollout_review.assignment_distribution ORDER BY assignment_id",output/'results/randomization_distribution.csv')
 decimals=int(brief['numeric_decimals']);summary=json.loads(scalar(a.psql,a.database_url,f"SELECT json_build_object('randomization_unit','cluster_id','theta',round(theta::numeric,{decimals}),'observed_adjusted_effect',round(({observed})::numeric,{decimals}),'assignment_count',(SELECT count(*) FROM rollout_review.assignment_distribution),'extreme_count',(SELECT count(*) FROM rollout_review.assignment_distribution WHERE abs(overall_effect)>=abs(({observed})::numeric)),'exact_two_sided_p',round((SELECT count(*)::numeric FROM rollout_review.assignment_distribution WHERE abs(overall_effect)>=abs(({observed})::numeric))/(SELECT count(*) FROM rollout_review.assignment_distribution),{decimals})) FROM rollout_review.cuped_constants"))
 alpha=float(brief['decision_alpha']);summary['decision_alpha']=alpha;summary['review_outcome']='EXPAND_REVIEW' if float(summary['observed_adjusted_effect'])>0 and float(summary['exact_two_sided_p'])<=alpha else 'HOLD_SCOPE'
 (output/'results/decision_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,sort_keys=True)+'\n',encoding='utf-8')
 (output/'README.txt').write_text('产品委员会先看results中的decision_summary.json，再结合stratum_effects.csv判断收益是否集中在少数区域。cluster_metrics.csv保留基线调整过程，randomization_distribution.csv保存分层约束下的完整双侧分布。\n\nsql保存PostgreSQL分析关系，tools保存本地构建入口。新的流量池指标到齐后，实验分析师可以沿用同一口径重新计算。\n',encoding='utf-8')
 done['ok']=True
if __name__=='__main__':main()
