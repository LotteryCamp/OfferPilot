-- 0030_official_index.sql
-- OfferPilot · 官方站点中心索引
--
-- 官方站点清单增加中心来源、学校别名与导入状态；入口增加推荐/接收用途。
-- 中心索引通过版本化 JSON 同步，管理员保留本地启停、备注与本地追加站点。

ALTER TABLE ops.official_site
    ADD COLUMN central_id varchar(64),
    ADD COLUMN aliases text[] NOT NULL DEFAULT '{}',
    ADD COLUMN source varchar(16) NOT NULL DEFAULT 'local',
    ADD COLUMN local_enabled boolean,
    ADD COLUMN central_missing boolean NOT NULL DEFAULT false;

ALTER TABLE ops.official_site
    ADD CONSTRAINT ck_official_site_source CHECK (
        source IN ('central', 'local')
    ),
    ADD CONSTRAINT ck_official_site_central_id CHECK (
        (source = 'central' AND central_id IS NOT NULL)
        OR (source = 'local' AND central_id IS NULL)
    );

CREATE UNIQUE INDEX uq_official_site_central_id
    ON ops.official_site (central_id) WHERE central_id IS NOT NULL;

COMMENT ON COLUMN ops.official_site.central_id IS
    '中心索引记录标识；本地追加站点为空';
COMMENT ON COLUMN ops.official_site.aliases IS
    '学校简称与常见写法，用于爬虫匹配';
COMMENT ON COLUMN ops.official_site.source IS
    '来源：central 为中心索引，local 为管理员追加';
COMMENT ON COLUMN ops.official_site.local_enabled IS
    '管理员对中心记录的启停覆盖；为空时跟随中心';
COMMENT ON COLUMN ops.official_site.central_missing IS
    '记录已从中心索引移除，保留本地记录并停用';

ALTER TABLE ops.official_site_entry
    ADD COLUMN purpose varchar(16) NOT NULL DEFAULT 'both';

ALTER TABLE ops.official_site_entry
    ADD CONSTRAINT ck_official_site_entry_purpose CHECK (
        purpose IN ('recommendation', 'admission', 'both')
    );

COMMENT ON COLUMN ops.official_site_entry.purpose IS
    '入口用途：recommendation 本校推荐、admission 外校接收、both 通用';

CREATE TABLE ops.official_index_sync (
    singleton    boolean PRIMARY KEY DEFAULT true,
    revision     bigint,
    source_url   text,
    synced_at    timestamptz,
    attempted_at timestamptz,
    site_count   integer NOT NULL DEFAULT 0,
    error        jsonb,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_official_index_sync_singleton CHECK (singleton),
    CONSTRAINT ck_official_index_sync_revision CHECK (
        revision IS NULL OR revision > 0
    ),
    CONSTRAINT ck_official_index_sync_site_count CHECK (site_count >= 0)
);

COMMENT ON TABLE ops.official_index_sync IS
    '中心官方站点索引的最近同步版本、时间与错误';

CREATE TRIGGER trg_official_index_sync_touch
    BEFORE UPDATE ON ops.official_index_sync
    FOR EACH ROW EXECUTE FUNCTION core.touch_updated_at();

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        GRANT SELECT, INSERT, UPDATE ON ops.official_index_sync TO offerpilot_app;
    END IF;
END $$;