-- 0032_chat.sql
-- OfferPilot · Pilot 助手会话、消息与待确认操作
--
-- 会话按工作区与所有者隔离；消息与操作沿会话归属启用行级安全策略。
-- 助手的一次用户输入生成一个 turn，助手文本、工具调用与工具结果共享 turn_id。
-- 写入工具先登记待确认操作，用户确认后复用同一 operation_id 执行。

CREATE TABLE core.chat_conversation (
    id                uuid PRIMARY KEY,
    workspace_id      uuid NOT NULL REFERENCES core.workspace (id) ON DELETE CASCADE,
    owner_id          uuid NOT NULL REFERENCES core.app_user (id) ON DELETE CASCADE,
    context_matter_id uuid REFERENCES core.matter (id) ON DELETE SET NULL,
    title             text NOT NULL,
    created_at        timestamptz NOT NULL,
    updated_at        timestamptz NOT NULL,
    last_message_at   timestamptz,
    CONSTRAINT ck_chat_conversation_title
        CHECK (char_length(title) BETWEEN 1 AND 120)
);

CREATE INDEX ix_chat_conversation_owner
    ON core.chat_conversation (owner_id, updated_at DESC);

CREATE TABLE core.chat_message (
    id             uuid PRIMARY KEY,
    conversation_id uuid NOT NULL
        REFERENCES core.chat_conversation (id) ON DELETE CASCADE,
    turn_id        uuid NOT NULL,
    seq            bigint NOT NULL,
    role           text NOT NULL,
    content        text NOT NULL DEFAULT '',
    tool_calls     jsonb NOT NULL DEFAULT '[]'::jsonb,
    tool_call_id   text,
    tool_name      text,
    status         text NOT NULL,
    error          jsonb,
    contains_personal_data boolean NOT NULL DEFAULT false,
    created_at     timestamptz NOT NULL,
    CONSTRAINT ck_chat_message_role
        CHECK (role IN ('user', 'assistant', 'tool')),
    CONSTRAINT ck_chat_message_status
        CHECK (status IN (
            'running',
            'complete',
            'failed',
            'awaiting_confirmation',
            'executing',
            'succeeded',
            'rejected'
        )),
    CONSTRAINT ck_chat_message_tool_calls
        CHECK (jsonb_typeof(tool_calls) = 'array'),
    CONSTRAINT ck_chat_message_tool_identity
        CHECK (
            (role = 'tool')
            = (tool_call_id IS NOT NULL AND tool_name IS NOT NULL)
        ),
    CONSTRAINT ck_chat_message_tool_calls_role
        CHECK (role = 'assistant' OR jsonb_array_length(tool_calls) = 0),
    CONSTRAINT uq_chat_message_seq
        UNIQUE (conversation_id, seq)
);

CREATE INDEX ix_chat_message_conversation
    ON core.chat_message (conversation_id, seq);

CREATE INDEX ix_chat_message_turn
    ON core.chat_message (conversation_id, turn_id, seq);

CREATE TABLE core.chat_action (
    id                   uuid PRIMARY KEY,
    conversation_id      uuid NOT NULL
        REFERENCES core.chat_conversation (id) ON DELETE CASCADE,
    assistant_message_id uuid NOT NULL
        REFERENCES core.chat_message (id) ON DELETE CASCADE,
    tool_message_id      uuid NOT NULL
        REFERENCES core.chat_message (id) ON DELETE CASCADE,
    tool_call_id         text NOT NULL,
    tool_name            text NOT NULL,
    arguments            jsonb NOT NULL,
    summary              text NOT NULL,
    status               text NOT NULL,
    operation_id         uuid NOT NULL,
    result               jsonb,
    error                jsonb,
    created_at           timestamptz NOT NULL,
    decided_at           timestamptz,
    CONSTRAINT ck_chat_action_status
        CHECK (status IN ('pending', 'executing', 'succeeded', 'failed', 'rejected')),
    CONSTRAINT ck_chat_action_arguments
        CHECK (jsonb_typeof(arguments) = 'object'),
    CONSTRAINT uq_chat_action_operation
        UNIQUE (operation_id)
);

CREATE INDEX ix_chat_action_conversation
    ON core.chat_action (conversation_id, created_at);

CREATE INDEX ix_chat_action_status
    ON core.chat_action (status, created_at);

ALTER TABLE core.chat_conversation ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.chat_message ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.chat_action ENABLE ROW LEVEL SECURITY;

CREATE POLICY chat_conversation_owner
    ON core.chat_conversation
    USING (
        workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1
            FROM core.workspace w
            WHERE w.id = chat_conversation.workspace_id
              AND w.owner_id = chat_conversation.owner_id
        )
    )
    WITH CHECK (
        workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1
            FROM core.workspace w
            WHERE w.id = chat_conversation.workspace_id
              AND w.owner_id = chat_conversation.owner_id
        )
    );

CREATE POLICY chat_message_by_conversation
    ON core.chat_message
    USING (EXISTS (
        SELECT 1
        FROM core.chat_conversation c
        WHERE c.id = chat_message.conversation_id
          AND c.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ))
    WITH CHECK (EXISTS (
        SELECT 1
        FROM core.chat_conversation c
        WHERE c.id = chat_message.conversation_id
          AND c.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ));

CREATE POLICY chat_action_by_conversation
    ON core.chat_action
    USING (EXISTS (
        SELECT 1
        FROM core.chat_conversation c
        WHERE c.id = chat_action.conversation_id
          AND c.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ))
    WITH CHECK (EXISTS (
        SELECT 1
        FROM core.chat_conversation c
        WHERE c.id = chat_action.conversation_id
          AND c.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ));

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON core.chat_conversation TO offerpilot_app;
        GRANT SELECT, INSERT, UPDATE ON core.chat_message TO offerpilot_app;
        GRANT SELECT, INSERT, UPDATE ON core.chat_action TO offerpilot_app;
    END IF;
END $$;

COMMENT ON TABLE core.chat_conversation IS
    'Pilot 助手会话；按所有者与工作区隔离，可绑定当前事项上下文';
COMMENT ON TABLE core.chat_message IS
    '会话消息；一次用户输入内的助手文本、工具调用与工具结果共享 turn_id';
COMMENT ON COLUMN core.chat_message.tool_calls IS
    '助手消息声明的工具调用：[{"id","name","arguments"}]';
COMMENT ON COLUMN core.chat_message.content IS
    '用户或助手文本；tool 消息保存工具结果的 JSON 文本';
COMMENT ON COLUMN core.chat_message.contains_personal_data IS
    '该轮是否读取过个人事实；授权关闭时整轮不进入模型上下文';
COMMENT ON TABLE core.chat_action IS
    '写入工具生成的待确认操作；确认后以 operation_id 幂等执行';
COMMENT ON COLUMN core.chat_action.arguments IS
    '工具调用参数，确认卡片与执行共同使用';
COMMENT ON COLUMN core.chat_action.result IS
    '工具执行结果摘要';