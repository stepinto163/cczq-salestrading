-- 仅只读诊断；在QA BaseSvr实际使用的DM数据库执行。三只券包含一只页面有值的对照券。
BEGIN READ ONLY;
SET LOCAL statement_timeout = '10s';

-- 1. 主映射与筛选宽表；保留全部主映射，检查重复/删除及券码后缀。
SELECT m.id, m.bond_code, m.bond_uni_code, m.deleted, m.update_time,
       f.cs_yield, f.cs_ytm, f.cs_yte
FROM public.main_bond m
LEFT JOIN public.onshore_bond_filter f
  ON f.bond_code = m.bond_code AND f.deleted = 0
WHERE m.bond_code IN ('104991.IB', '260210.IB', '260016.IB')
ORDER BY m.bond_code, m.update_time DESC NULLS LAST, m.id DESC;

-- 2. 最近5条原始中证明细，包括空日期与已删除记录，观察来源及到期/行权两组。
SELECT m.bond_code, m.bond_uni_code, v.*
FROM public.main_bond m
LEFT JOIN LATERAL (
  SELECT c.id, c.valuation_date, c.update_time, c.deleted, c.reliability,
         c.valuation_yield_m, c.valuation_net_price_m, c.valuation_full_price_m,
         c.valuation_yield_e, c.valuation_net_price_e, c.valuation_full_price_e
  FROM public.cs_bond_valuation c
  WHERE c.bond_uni_code = m.bond_uni_code
  ORDER BY c.valuation_date DESC NULLS FIRST, c.update_time DESC NULLS LAST, c.id DESC
  LIMIT 5
) v ON TRUE
WHERE m.bond_code IN ('104991.IB', '260210.IB', '260016.IB')
  AND (m.deleted IS NULL OR m.deleted = 0);

-- 3. 复刻当前BaseSvr取数规则，LEFT JOIN用于把被生产INNER JOIN排除的券也显示出来。
-- 注意：原SQL日期DESC未写NULLS LAST。如存在空日期，可能选出NULL并无法与后续明细相等关联。
SELECT m.bond_code, m.bond_uni_code, d.latest_date,
       v.id AS valuation_id, v.valuation_yield_m, v.valuation_net_price_m,
       v.valuation_full_price_m, v.valuation_yield_e, v.valuation_net_price_e,
       v.valuation_full_price_e, v.reliability, v.update_time
FROM public.main_bond m
LEFT JOIN LATERAL (
  SELECT c.valuation_date AS latest_date
  FROM public.cs_bond_valuation c
  WHERE c.bond_uni_code = m.bond_uni_code AND (c.deleted IS NULL OR c.deleted = 0)
  ORDER BY c.valuation_date DESC LIMIT 1
) d ON TRUE
LEFT JOIN LATERAL (
  SELECT c2.* FROM public.cs_bond_valuation c2
  WHERE c2.bond_uni_code = m.bond_uni_code AND (c2.deleted IS NULL OR c2.deleted = 0)
    AND c2.valuation_date = d.latest_date
  ORDER BY c2.update_time DESC NULLS LAST, c2.id DESC LIMIT 1
) v ON TRUE
WHERE m.bond_code IN ('104991.IB', '260210.IB', '260016.IB')
  AND (m.deleted IS NULL OR m.deleted = 0);
ROLLBACK;
