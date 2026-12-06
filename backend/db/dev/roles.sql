-- dev/roles.sql
-- 应用角色脚本。由数据库所有者执行。
--
-- 应用必须用这个非所有者角色连接；表所有者会绕过 RLS。
-- 重复执行会将 offerpilot_app 的口令重置为传入值。
-- 未传入 app_password 时使用开发默认口令；部署时由应用容器生成口令，
-- 并通过 psql -v app_password=... 注入。

\if :{?app_password}
\else
\set app_password offerpilot_dev_only
\endif

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        CREATE ROLE offerpilot_app LOGIN;
    END IF;
END $$;

ALTER ROLE offerpilot_app PASSWORD :'app_password';

GRANT USAGE ON SCHEMA core, ops TO offerpilot_app;

-- 账户注册、登录与管理员账户管理所需的最小列权限。
GRANT SELECT (
    id, email, display_name, password_hash, account_type, status,
    created_at, updated_at, deleted_at, avatar_version
)
    ON core.app_user TO offerpilot_app;
GRANT INSERT (
    id, email, display_name, password_hash, account_type, status,
    created_at, updated_at, deleted_at
)
    ON core.app_user TO offerpilot_app;
GRANT UPDATE (
    display_name, email, password_hash, account_type, status, deleted_at,
    updated_at, avatar_version
)
    ON core.app_user TO offerpilot_app;
GRANT SELECT, INSERT ON core.workspace TO offerpilot_app;
GRANT SELECT ON core.matter_type, core.template_version TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON core.user_session TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON core.login_throttle TO offerpilot_app;
GRANT SELECT ON core.v_matter_overview, core.v_plan_detail, core.v_task_list TO offerpilot_app;

-- 共享来源层：应用登记来源、追加快照与证据；快照与证据写入后不可修改。
GRANT SELECT, INSERT, UPDATE ON ops.source TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE ON ops.snapshot TO offerpilot_app;
GRANT SELECT, INSERT ON ops.evidence TO offerpilot_app;

-- 事项聚合
GRANT SELECT, INSERT, UPDATE ON core.matter, core.requirement TO offerpilot_app;
GRANT DELETE ON core.matter, core.task TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON core.requirement_self_check TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE ON core.fact, core.fact_version TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON core.fact_document TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE
    ON core.model_fact_access_consent, core.model_fact_access_grant TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON core.matter_source TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON core.agent_run TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON core.retrieval_run TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON core.retrieval_item TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE ON ops.source_refresh_run TO offerpilot_app;
GRANT SELECT, INSERT ON ops.source_refresh_item TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE
    ON ops.official_site, ops.official_site_entry TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE ON ops.official_index_sync TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE
    ON core.candidate_plan, core.candidate_plan_item, core.candidate_plan_item_source
    TO offerpilot_app;
GRANT SELECT, INSERT ON core.candidate_plan_decision TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE ON core.task TO offerpilot_app;
GRANT SELECT, INSERT ON core.task_status_event TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE
    ON core.material, core.material_version, core.material_operation TO offerpilot_app;
GRANT SELECT, INSERT ON core.material_export TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON core.chat_conversation TO offerpilot_app;
GRANT SELECT, INSERT, UPDATE ON core.chat_message, core.chat_action TO offerpilot_app;
GRANT EXECUTE ON FUNCTION core.mark_interrupted_agent_runs() TO offerpilot_app;

COMMENT ON ROLE offerpilot_app IS
    'OfferPilot 应用角色；受 RLS 约束，快照与证据只增不改';
