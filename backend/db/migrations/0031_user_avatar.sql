-- 0031_user_avatar.sql
-- OfferPilot · 用户头像
--
-- avatar_version 为空表示未设置头像；有值时对应 GET /api/v1/auth/avatar?v=<version>。
-- 头像文件按账户标识保存，版本用于替换后使浏览器缓存失效。

ALTER TABLE core.app_user
    ADD COLUMN avatar_version varchar(32);

COMMENT ON COLUMN core.app_user.avatar_version IS
    '当前头像版本；为空表示未设置头像';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        GRANT SELECT (avatar_version), UPDATE (avatar_version)
            ON core.app_user TO offerpilot_app;
    END IF;
END $$;