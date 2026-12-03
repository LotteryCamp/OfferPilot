-- 0027_candidate_plan_gaps.sql
-- OfferPilot · 候选计划级缺口
--
-- 运行级合并缺口随候选计划持久化。文档级 missing_basis、scope_unclear、ambiguous_clause
-- 等未挂到具体要求 self_check 的缺口在计划确认时校验，并在候选详情中展示。
-- gaps 是 JSON 数组，元素结构与 core.requirement_self_check.gaps 一致：
--   {"gap_type": "...", "description": "...", "locator": "...|null",
--    "source_id": "uuid|null", "snapshot_id": "uuid|null"}

ALTER TABLE core.candidate_plan
    ADD COLUMN gaps jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE core.candidate_plan
    ADD CONSTRAINT ck_candidate_plan_gaps CHECK (jsonb_typeof(gaps) = 'array');

COMMENT ON COLUMN core.candidate_plan.gaps IS
    '候选计划级缺口；确认时按关键缺口类型阻塞，要求级缺口仍由 core.requirement_self_check 承载';
