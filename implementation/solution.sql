CREATE SCHEMA rollout_review;
SET search_path=rollout_review,public;

CREATE TABLE cluster_assignment(
  stratum text NOT NULL,
  cluster_id text PRIMARY KEY,
  variant text NOT NULL CHECK(variant IN ('CONTROL','TREATMENT')),
  UNIQUE(stratum,cluster_id)
);

CREATE TABLE user_period_metrics(
  user_id text NOT NULL,
  cluster_id text NOT NULL REFERENCES cluster_assignment(cluster_id),
  period text NOT NULL CHECK(period IN ('PRE','POST')),
  metric_value numeric(14,4) NOT NULL CHECK(metric_value>=0),
  PRIMARY KEY(user_id,period)
);

CREATE VIEW cluster_metrics AS
SELECT a.stratum,a.cluster_id,a.variant,
       count(*) FILTER(WHERE m.period='PRE')::integer AS pre_n,
       count(*) FILTER(WHERE m.period='POST')::integer AS post_n,
       avg(m.metric_value) FILTER(WHERE m.period='PRE') AS pre_mean,
       avg(m.metric_value) FILTER(WHERE m.period='POST') AS post_mean
FROM cluster_assignment a JOIN user_period_metrics m USING(cluster_id)
GROUP BY a.stratum,a.cluster_id,a.variant;

CREATE VIEW cuped_constants AS
SELECT avg(pre_mean) AS grand_pre_mean,
       covar_samp(post_mean,pre_mean) AS pre_post_covar,
       var_samp(pre_mean) AS pre_variance,
       covar_samp(post_mean,pre_mean)/nullif(var_samp(pre_mean),0) AS theta
FROM cluster_metrics;

CREATE VIEW cluster_adjusted AS
SELECT c.*,c.post_mean-k.theta*(c.pre_mean-k.grand_pre_mean) AS adjusted_post
FROM cluster_metrics c CROSS JOIN cuped_constants k;

CREATE VIEW stratum_effects AS
SELECT stratum,
       count(*) FILTER(WHERE variant='CONTROL')::integer AS control_clusters,
       count(*) FILTER(WHERE variant='TREATMENT')::integer AS treatment_clusters,
       avg(post_mean) FILTER(WHERE variant='TREATMENT')-avg(post_mean) FILTER(WHERE variant='CONTROL') AS raw_effect,
       avg(adjusted_post) FILTER(WHERE variant='TREATMENT')-avg(adjusted_post) FILTER(WHERE variant='CONTROL') AS adjusted_effect
FROM cluster_adjusted GROUP BY stratum;

CREATE VIEW candidate_pair AS
SELECT c1.stratum,
       row_number() OVER(PARTITION BY c1.stratum ORDER BY c1.cluster_id,c2.cluster_id)::integer AS pair_id,
       c1.cluster_id AS treated_cluster_1,c2.cluster_id AS treated_cluster_2
FROM cluster_assignment c1 JOIN cluster_assignment c2
  ON c2.stratum=c1.stratum AND c2.cluster_id>c1.cluster_id;

CREATE VIEW assignment_lattice AS
SELECT row_number() OVER(ORDER BY a.pair_id,b.pair_id,c.pair_id,d.pair_id)::integer AS assignment_id,
       a.treated_cluster_1 AS a1,a.treated_cluster_2 AS a2,
       b.treated_cluster_1 AS b1,b.treated_cluster_2 AS b2,
       c.treated_cluster_1 AS c1,c.treated_cluster_2 AS c2,
       d.treated_cluster_1 AS d1,d.treated_cluster_2 AS d2
FROM candidate_pair a CROSS JOIN candidate_pair b CROSS JOIN candidate_pair c CROSS JOIN candidate_pair d
WHERE a.stratum='A' AND b.stratum='B' AND c.stratum='C' AND d.stratum='D';

CREATE VIEW assignment_long AS
SELECT l.assignment_id,x.stratum,x.cluster_id,x.adjusted_post,
       CASE x.stratum
         WHEN 'A' THEN x.cluster_id IN(l.a1,l.a2)
         WHEN 'B' THEN x.cluster_id IN(l.b1,l.b2)
         WHEN 'C' THEN x.cluster_id IN(l.c1,l.c2)
         WHEN 'D' THEN x.cluster_id IN(l.d1,l.d2)
       END AS permuted_treatment,
       x.variant='TREATMENT' AS observed_treatment
FROM assignment_lattice l CROSS JOIN cluster_adjusted x;

CREATE VIEW assignment_stratum_effect AS
SELECT assignment_id,stratum,
       avg(adjusted_post) FILTER(WHERE permuted_treatment)-avg(adjusted_post) FILTER(WHERE NOT permuted_treatment) AS stratum_effect,
       bool_and(permuted_treatment=observed_treatment) AS matches_observed
FROM assignment_long GROUP BY assignment_id,stratum;

CREATE VIEW assignment_distribution AS
SELECT assignment_id,avg(stratum_effect) AS overall_effect,bool_and(matches_observed) AS is_observed
FROM assignment_stratum_effect GROUP BY assignment_id;
