-- 0021_remove_fact_scope_dates.sql
-- 事实版本不再保存统计范围与生效日期。

ALTER TABLE core.fact_version
    DROP COLUMN scope,
    DROP COLUMN valid_from;