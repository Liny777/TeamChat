-- ============================================================================
-- TeamChat PostgreSQL 16 完整建表脚本（DBA 审批 / 内网 Docker 部署专用）
-- 版本：v2 评审闭环版（与 backend/app/models.py 100% 对齐）
-- 说明：
--   1. 应用运行时已移除自动建表 / 删表 / 建扩展（DDL）逻辑。
--   2. 请由 DBA 使用具备 DDL 权限的账号在目标数据库中执行本脚本。
--   3. 全脚本幂等（IF NOT EXISTS），支持重复安全执行。
--   4. 建表后请按需执行 seed_minimal.sql（生产最小初始化）或 python -m app.seed（演示数据）。
-- ============================================================================

BEGIN;

-- 1. 启用 pgvector 扩展（用于后续知识库向量检索；若目标库未安装 pgvector 可先注释）
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

-- 2. 原子编号序列（保障高并发建单 Qxxxx 与文档 Dxxx 不冲突）
CREATE SEQUENCE IF NOT EXISTS public.ticket_id_seq
    START WITH 1027
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

CREATE SEQUENCE IF NOT EXISTS public.doc_id_seq
    START WITH 121
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- ----------------------------------------------------------------------------
-- 3. 用户与权限表
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.users (
    id              VARCHAR(64)              NOT NULL,
    name            VARCHAR(64)              NOT NULL,
    role_label      VARCHAR(128)             NOT NULL,
    is_admin        BOOLEAN                  NOT NULL DEFAULT FALSE,
    is_user_only    BOOLEAN                  NOT NULL DEFAULT FALSE,
    is_active       BOOLEAN                  NOT NULL DEFAULT TRUE,
    base_answers    INTEGER                  NOT NULL DEFAULT 0,
    base_manuals    INTEGER                  NOT NULL DEFAULT 0,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT users_pkey PRIMARY KEY (id),
    CONSTRAINT users_name_key UNIQUE (name)
);
COMMENT ON TABLE public.users IS '团队成员与项目用户表';

-- ----------------------------------------------------------------------------
-- 4. 责任田大域表
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.responsibility_groups (
    id              VARCHAR(32)              NOT NULL,
    title           VARCHAR(128)             NOT NULL,
    topics_json     TEXT                     NOT NULL DEFAULT '[]',
    color           VARCHAR(32)              NOT NULL DEFAULT '#2867fc',
    sort_index      INTEGER                  NOT NULL DEFAULT 0,
    layer           INTEGER                  NOT NULL DEFAULT 0,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT responsibility_groups_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE public.responsibility_groups IS '一级责任田（项目架构域）';

-- ----------------------------------------------------------------------------
-- 5. 责任田子模块表（支持同一负责人管理多个子模块，仅约束同模块主备不能同人）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.responsibility_modules (
    id                  VARCHAR(32)              NOT NULL,
    group_id            VARCHAR(32)              NOT NULL,
    title               VARCHAR(128)             NOT NULL,
    title_key           VARCHAR(128)             NOT NULL,
    count_label         INTEGER                  NOT NULL DEFAULT 0,
    owner_id            VARCHAR(64)              NOT NULL,
    backup_id           VARCHAR(64)              NOT NULL,
    description         TEXT                     NOT NULL DEFAULT '',
    repo_mapping_json   TEXT                     NOT NULL DEFAULT '[]',
    created_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT responsibility_modules_pkey PRIMARY KEY (id),
    CONSTRAINT ck_module_owner_ne_backup CHECK (owner_id <> backup_id),
    CONSTRAINT uq_module_group_title UNIQUE (group_id, title_key),
    CONSTRAINT responsibility_modules_group_id_fkey
        FOREIGN KEY (group_id) REFERENCES public.responsibility_groups (id) ON DELETE RESTRICT,
    CONSTRAINT responsibility_modules_owner_id_fkey
        FOREIGN KEY (owner_id) REFERENCES public.users (id),
    CONSTRAINT responsibility_modules_backup_id_fkey
        FOREIGN KEY (backup_id) REFERENCES public.users (id)
);
COMMENT ON TABLE public.responsibility_modules IS '责任田子模块及主备负责人配置';

-- ----------------------------------------------------------------------------
-- 6. 系统全局运行配置单例表（不存放可变积分分值，遵循评审 #6）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.system_settings (
    id                      INTEGER                  NOT NULL DEFAULT 1,
    duty_user_id            VARCHAR(64)              NOT NULL,
    escalation_owner_id     VARCHAR(64)              NOT NULL,
    escalation_backup_id    VARCHAR(64)              NOT NULL,
    overload_threshold      INTEGER                  NOT NULL DEFAULT 3,
    escalate_minutes        INTEGER                  NOT NULL DEFAULT 30,
    ai_degrade_mode         VARCHAR(32)              NOT NULL DEFAULT 'auto',
    updated_at              TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT system_settings_pkey PRIMARY KEY (id),
    CONSTRAINT ck_settings_singleton CHECK (id = 1),
    CONSTRAINT ck_settings_overload_pos CHECK (overload_threshold >= 1),
    CONSTRAINT ck_settings_escalate_pos CHECK (escalate_minutes >= 1),
    CONSTRAINT ck_settings_ai_degrade_mode CHECK (ai_degrade_mode IN ('auto', 'force_manual')),
    CONSTRAINT system_settings_duty_user_id_fkey
        FOREIGN KEY (duty_user_id) REFERENCES public.users (id),
    CONSTRAINT system_settings_escalation_owner_id_fkey
        FOREIGN KEY (escalation_owner_id) REFERENCES public.users (id),
    CONSTRAINT system_settings_escalation_backup_id_fkey
        FOREIGN KEY (escalation_backup_id) REFERENCES public.users (id)
);
COMMENT ON TABLE public.system_settings IS '系统全局运行配置单例表（id=1，变更不追溯在途工单）';

-- ----------------------------------------------------------------------------
-- 7. 工单主表
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.tickets (
    id                  VARCHAR(32)              NOT NULL,
    client_request_id   VARCHAR(128)             NOT NULL,
    module_id           VARCHAR(32),
    title               VARCHAR(300)             NOT NULL,
    author_id           VARCHAR(64)              NOT NULL,
    handler_id          VARCHAR(64),
    duty_user_id        VARCHAR(64)              NOT NULL,
    status              VARCHAR(32)              NOT NULL DEFAULT 'pending_accept',
    receiver_role       VARCHAR(32)              NOT NULL DEFAULT 'primary',
    routing_source      VARCHAR(32)              NOT NULL DEFAULT 'ai_classified',
    next_action         VARCHAR(64)              NOT NULL DEFAULT 'escalate_backup',
    ai_status           VARCHAR(32)              NOT NULL DEFAULT 'none',
    round_no            INTEGER                  NOT NULL DEFAULT 1,
    version             INTEGER                  NOT NULL DEFAULT 1,
    is_seed             BOOLEAN                  NOT NULL DEFAULT FALSE,
    assigned_at         TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    due_at              TIMESTAMP WITH TIME ZONE,
    last_activity_at    TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at         TIMESTAMP WITH TIME ZONE,
    created_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT tickets_pkey PRIMARY KEY (id),
    CONSTRAINT uq_ticket_author_req UNIQUE (author_id, client_request_id),
    CONSTRAINT ck_ticket_status CHECK (
        status IN ('ai_answered', 'pending_accept', 'in_progress', 'pending_confirm', 'resolved')
    ),
    CONSTRAINT ck_ticket_receiver_role CHECK (
        receiver_role IN ('none', 'primary', 'backup', 'duty', 'admin_triage', 'escalation_final')
    ),
    CONSTRAINT ck_ticket_routing_source CHECK (
        routing_source IN ('user_selected', 'ai_classified', 'fallback_manual', 'admin_assigned', 'unknown_duty')
    ),
    CONSTRAINT ck_ticket_ai_status CHECK (
        ai_status IN ('none', 'pending', 'completed', 'failed', 'skipped', 'degraded')
    ),
    CONSTRAINT tickets_module_id_fkey
        FOREIGN KEY (module_id) REFERENCES public.responsibility_modules (id),
    CONSTRAINT tickets_author_id_fkey
        FOREIGN KEY (author_id) REFERENCES public.users (id),
    CONSTRAINT tickets_handler_id_fkey
        FOREIGN KEY (handler_id) REFERENCES public.users (id),
    CONSTRAINT tickets_duty_user_id_fkey
        FOREIGN KEY (duty_user_id) REFERENCES public.users (id)
);
COMMENT ON TABLE public.tickets IS '问答工单主表（含乐观锁 version、分派轮次 round_no 与 AI 降级路由标识）';

CREATE INDEX IF NOT EXISTS idx_ticket_due
    ON public.tickets (due_at)
    WHERE status = 'pending_accept';

CREATE INDEX IF NOT EXISTS idx_ticket_triage
    ON public.tickets (created_at)
    WHERE module_id IS NULL AND status = 'pending_accept';

CREATE INDEX IF NOT EXISTS idx_tickets_handler_status
    ON public.tickets (handler_id, status);

CREATE INDEX IF NOT EXISTS idx_tickets_author_created
    ON public.tickets (author_id, created_at DESC);

-- ----------------------------------------------------------------------------
-- 8. 工单协查人关系表
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.ticket_helpers (
    id              VARCHAR(64)              NOT NULL,
    ticket_id       VARCHAR(32)              NOT NULL,
    user_id         VARCHAR(64)              NOT NULL,
    invited_by_id   VARCHAR(64)              NOT NULL,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ticket_helpers_pkey PRIMARY KEY (id),
    CONSTRAINT uq_ticket_helper UNIQUE (ticket_id, user_id),
    CONSTRAINT ticket_helpers_ticket_id_fkey
        FOREIGN KEY (ticket_id) REFERENCES public.tickets (id) ON DELETE CASCADE,
    CONSTRAINT ticket_helpers_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES public.users (id),
    CONSTRAINT ticket_helpers_invited_by_id_fkey
        FOREIGN KEY (invited_by_id) REFERENCES public.users (id)
);
COMMENT ON TABLE public.ticket_helpers IS '工单协查人员表（受邀协查人可提交正式答复并首次 +1 分）';

-- ----------------------------------------------------------------------------
-- 9. AI 生成记录表（解耦流式/异步生成与建单事务）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.ai_generations (
    id                  VARCHAR(64)              NOT NULL,
    ticket_id           VARCHAR(32)              NOT NULL,
    status              VARCHAR(32)              NOT NULL DEFAULT 'pending',
    predicted_module_id VARCHAR(32),
    confidence          VARCHAR(32)              NOT NULL DEFAULT 'none',
    answer_text         TEXT,
    citations_json      TEXT                     NOT NULL DEFAULT '[]',
    sandbox_used        BOOLEAN                  NOT NULL DEFAULT FALSE,
    error_message       TEXT,
    created_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at        TIMESTAMP WITH TIME ZONE,
    CONSTRAINT ai_generations_pkey PRIMARY KEY (id),
    CONSTRAINT ck_ai_gen_status CHECK (
        status IN ('pending', 'completed', 'failed', 'skipped', 'superseded')
    ),
    CONSTRAINT ai_generations_ticket_id_fkey
        FOREIGN KEY (ticket_id) REFERENCES public.tickets (id) ON DELETE CASCADE
);
COMMENT ON TABLE public.ai_generations IS 'AI 分类与引用生成执行记录表';

-- ----------------------------------------------------------------------------
-- 10. 工单消息表
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.ticket_messages (
    id                  VARCHAR(64)              NOT NULL,
    ticket_id           VARCHAR(32)              NOT NULL,
    seq_no              INTEGER                  NOT NULL DEFAULT 1,
    author_id           VARCHAR(64),
    content             TEXT                     NOT NULL,
    is_human_answer     BOOLEAN                  NOT NULL DEFAULT FALSE,
    is_ai               BOOLEAN                  NOT NULL DEFAULT FALSE,
    ai_generation_id    VARCHAR(64),
    created_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ticket_messages_pkey PRIMARY KEY (id),
    CONSTRAINT ticket_messages_ticket_id_fkey
        FOREIGN KEY (ticket_id) REFERENCES public.tickets (id) ON DELETE CASCADE,
    CONSTRAINT ticket_messages_author_id_fkey
        FOREIGN KEY (author_id) REFERENCES public.users (id),
    CONSTRAINT ticket_messages_ai_generation_id_fkey
        FOREIGN KEY (ai_generation_id) REFERENCES public.ai_generations (id)
);
COMMENT ON TABLE public.ticket_messages IS '工单对话消息表（提问、追问、AI 回复、正式人工答复）';

CREATE INDEX IF NOT EXISTS idx_messages_ticket_seq
    ON public.ticket_messages (ticket_id, seq_no);

-- ----------------------------------------------------------------------------
-- 11. 原始截图附件表（严禁进入草稿、公开问答或 AI RAG）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.attachments (
    id              VARCHAR(64)              NOT NULL,
    ticket_id       VARCHAR(32),
    message_id      VARCHAR(64),
    uploader_id     VARCHAR(64)              NOT NULL,
    storage_key     VARCHAR(256)             NOT NULL,
    filename        VARCHAR(256)             NOT NULL,
    content_type    VARCHAR(64)              NOT NULL,
    size_bytes      INTEGER                  NOT NULL,
    sha256          VARCHAR(64)              NOT NULL,
    expires_at      TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT attachments_pkey PRIMARY KEY (id),
    CONSTRAINT attachments_storage_key_key UNIQUE (storage_key),
    CONSTRAINT attachments_ticket_id_fkey
        FOREIGN KEY (ticket_id) REFERENCES public.tickets (id) ON DELETE CASCADE,
    CONSTRAINT attachments_message_id_fkey
        FOREIGN KEY (message_id) REFERENCES public.ticket_messages (id) ON DELETE CASCADE,
    CONSTRAINT attachments_uploader_id_fkey
        FOREIGN KEY (uploader_id) REFERENCES public.users (id)
);
COMMENT ON TABLE public.attachments IS '私有截图暂存与消息绑定表（存储于 MinIO/S3 或本地目录）';

CREATE INDEX IF NOT EXISTS idx_att_orphan
    ON public.attachments (expires_at)
    WHERE message_id IS NULL;

-- ----------------------------------------------------------------------------
-- 12. 工单交接请求表（独立 transfer_id 防止撤回重发后的过期确认）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.ticket_transfers (
    id              VARCHAR(64)              NOT NULL,
    ticket_id       VARCHAR(32)              NOT NULL,
    from_user_id    VARCHAR(64)              NOT NULL,
    to_user_id      VARCHAR(64)              NOT NULL,
    note            TEXT                     NOT NULL DEFAULT '',
    status          VARCHAR(32)              NOT NULL DEFAULT 'pending',
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at     TIMESTAMP WITH TIME ZONE,
    CONSTRAINT ticket_transfers_pkey PRIMARY KEY (id),
    CONSTRAINT ck_transfer_status CHECK (
        status IN ('pending', 'accepted', 'rejected', 'cancelled')
    ),
    CONSTRAINT ticket_transfers_ticket_id_fkey
        FOREIGN KEY (ticket_id) REFERENCES public.tickets (id) ON DELETE CASCADE,
    CONSTRAINT ticket_transfers_from_user_id_fkey
        FOREIGN KEY (from_user_id) REFERENCES public.users (id),
    CONSTRAINT ticket_transfers_to_user_id_fkey
        FOREIGN KEY (to_user_id) REFERENCES public.users (id)
);
COMMENT ON TABLE public.ticket_transfers IS '工单交接请求表（同一工单同时仅允许一条 pending 交接）';

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_transfer
    ON public.ticket_transfers (ticket_id)
    WHERE status = 'pending';

-- ----------------------------------------------------------------------------
-- 13. 工单分派与流转审计日志表
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.ticket_assignment_logs (
    id              VARCHAR(64)              NOT NULL,
    ticket_id       VARCHAR(32)              NOT NULL,
    round_no        INTEGER                  NOT NULL,
    action          VARCHAR(64)              NOT NULL,
    actor_id        VARCHAR(64),
    from_user_id    VARCHAR(64),
    to_user_id      VARCHAR(64),
    receiver_role   VARCHAR(32),
    detail          TEXT                     NOT NULL DEFAULT '',
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ticket_assignment_logs_pkey PRIMARY KEY (id),
    CONSTRAINT ticket_assignment_logs_ticket_id_fkey
        FOREIGN KEY (ticket_id) REFERENCES public.tickets (id) ON DELETE CASCADE,
    CONSTRAINT ticket_assignment_logs_actor_id_fkey
        FOREIGN KEY (actor_id) REFERENCES public.users (id),
    CONSTRAINT ticket_assignment_logs_from_user_id_fkey
        FOREIGN KEY (from_user_id) REFERENCES public.users (id),
    CONSTRAINT ticket_assignment_logs_to_user_id_fkey
        FOREIGN KEY (to_user_id) REFERENCES public.users (id)
);
COMMENT ON TABLE public.ticket_assignment_logs IS '工单全生命周期分派、升级、交接与操作审计日志';

CREATE INDEX IF NOT EXISTS idx_logs_ticket_created
    ON public.ticket_assignment_logs (ticket_id, created_at);

-- ----------------------------------------------------------------------------
-- 14. 知识文档表（Wiki 手册 + 脱敏问答草稿/已发布问答）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.knowledge_docs (
    id                  VARCHAR(32)              NOT NULL,
    module_id           VARCHAR(32),
    doc_type            VARCHAR(16)              NOT NULL,
    title               VARCHAR(300)             NOT NULL,
    title_key           VARCHAR(300)             NOT NULL,
    body                TEXT                     NOT NULL DEFAULT '',
    wiki_url            TEXT,
    wiki_key            TEXT,
    pending_title       VARCHAR(300),
    pending_body        TEXT,
    pending_wiki_url    TEXT,
    has_pending_revision BOOLEAN                 NOT NULL DEFAULT FALSE,
    tags_json           TEXT                     NOT NULL DEFAULT '[]',
    author_id           VARCHAR(64)              NOT NULL,
    published_by_id     VARCHAR(64),
    is_published        BOOLEAN                  NOT NULL DEFAULT FALSE,
    first_published_at  TIMESTAMP WITH TIME ZONE,
    doc_version         INTEGER                  NOT NULL DEFAULT 1,
    source_ticket_id    VARCHAR(32),
    source_acl_json     TEXT                     NOT NULL DEFAULT '{"scope": "public"}',
    permission_version  INTEGER                  NOT NULL DEFAULT 1,
    is_seed             BOOLEAN                  NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT knowledge_docs_pkey PRIMARY KEY (id),
    CONSTRAINT ck_doc_type CHECK (doc_type IN ('manual', 'qa')),
    CONSTRAINT ck_doc_manual_wiki_required CHECK (
        doc_type <> 'manual' OR (wiki_key IS NOT NULL AND wiki_url IS NOT NULL)
    ),
    CONSTRAINT knowledge_docs_module_id_fkey
        FOREIGN KEY (module_id) REFERENCES public.responsibility_modules (id),
    CONSTRAINT knowledge_docs_author_id_fkey
        FOREIGN KEY (author_id) REFERENCES public.users (id),
    CONSTRAINT knowledge_docs_published_by_id_fkey
        FOREIGN KEY (published_by_id) REFERENCES public.users (id),
    CONSTRAINT knowledge_docs_source_ticket_id_fkey
        FOREIGN KEY (source_ticket_id) REFERENCES public.tickets (id) ON DELETE SET NULL
);
COMMENT ON TABLE public.knowledge_docs IS '知识库文档表（manual 仅登记 Wiki 链接，author_id 不可变）';

CREATE UNIQUE INDEX IF NOT EXISTS uq_wiki_key
    ON public.knowledge_docs (wiki_key)
    WHERE doc_type = 'manual';

CREATE UNIQUE INDEX IF NOT EXISTS uq_wiki_title
    ON public.knowledge_docs (module_id, title_key)
    WHERE doc_type = 'manual';

CREATE UNIQUE INDEX IF NOT EXISTS uq_docs_source_ticket
    ON public.knowledge_docs (source_ticket_id)
    WHERE source_ticket_id IS NOT NULL;

-- ----------------------------------------------------------------------------
-- 15. 积分账本表（追加写 + 类型与分值联合强约束 + 部分唯一防重）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.point_ledger (
    id              VARCHAR(64)              NOT NULL,
    user_id         VARCHAR(64)              NOT NULL,
    ref_type        VARCHAR(16)              NOT NULL,
    ref_id          VARCHAR(64)              NOT NULL,
    score           INTEGER                  NOT NULL,
    reason          VARCHAR(256)             NOT NULL,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT point_ledger_pkey PRIMARY KEY (id),
    CONSTRAINT ck_points CHECK (
        (ref_type = 'answer' AND score = 1) OR (ref_type = 'manual' AND score = 3)
    ),
    CONSTRAINT point_ledger_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES public.users (id)
);
COMMENT ON TABLE public.point_ledger IS '贡献积分流水账本（正式答复 +1，Wiki 手册首次发布 +3，问答发布 0）';

CREATE UNIQUE INDEX IF NOT EXISTS uq_answer
    ON public.point_ledger (ref_id, user_id)
    WHERE ref_type = 'answer';

CREATE UNIQUE INDEX IF NOT EXISTS uq_manual
    ON public.point_ledger (ref_id)
    WHERE ref_type = 'manual';

-- ----------------------------------------------------------------------------
-- 16. 事务发件箱表（保障通知投递可靠与轮次幂等，遵循评审 #3）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.outbox_events (
    id              VARCHAR(64)              NOT NULL,
    ticket_id       VARCHAR(32)              NOT NULL,
    round_no        INTEGER                  NOT NULL,
    event_type      VARCHAR(64)              NOT NULL,
    recipient_id    VARCHAR(64)              NOT NULL,
    payload_json    TEXT                     NOT NULL DEFAULT '{}',
    status          VARCHAR(16)              NOT NULL DEFAULT 'pending',
    attempts        INTEGER                  NOT NULL DEFAULT 0,
    last_error      TEXT,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at         TIMESTAMP WITH TIME ZONE,
    CONSTRAINT outbox_events_pkey PRIMARY KEY (id),
    CONSTRAINT uq_outbox_event_dedup UNIQUE (ticket_id, round_no, event_type, recipient_id),
    CONSTRAINT ck_outbox_status CHECK (status IN ('pending', 'sent', 'skipped', 'failed')),
    CONSTRAINT outbox_events_ticket_id_fkey
        FOREIGN KEY (ticket_id) REFERENCES public.tickets (id) ON DELETE CASCADE,
    CONSTRAINT outbox_events_recipient_id_fkey
        FOREIGN KEY (recipient_id) REFERENCES public.users (id)
);
COMMENT ON TABLE public.outbox_events IS '事务发件箱表（Worker 消费前校验轮次有效性）';

-- ----------------------------------------------------------------------------
-- 17. 站内待办通知表
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.notifications (
    id              VARCHAR(64)              NOT NULL,
    ticket_id       VARCHAR(32)              NOT NULL,
    round_no        INTEGER                  NOT NULL,
    event_type      VARCHAR(64)              NOT NULL,
    recipient_id    VARCHAR(64)              NOT NULL,
    title           VARCHAR(200)             NOT NULL,
    body            TEXT                     NOT NULL DEFAULT '',
    is_read         BOOLEAN                  NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT notifications_pkey PRIMARY KEY (id),
    CONSTRAINT uq_notification_dedup UNIQUE (ticket_id, round_no, event_type, recipient_id),
    CONSTRAINT notifications_ticket_id_fkey
        FOREIGN KEY (ticket_id) REFERENCES public.tickets (id) ON DELETE CASCADE,
    CONSTRAINT notifications_recipient_id_fkey
        FOREIGN KEY (recipient_id) REFERENCES public.users (id)
);
COMMENT ON TABLE public.notifications IS '站内通知与待办表';

CREATE INDEX IF NOT EXISTS idx_notifications_recipient_read
    ON public.notifications (recipient_id, is_read, created_at DESC);

COMMIT;

-- ============================================================================
-- 可选：内网最小权限应用账号授权模板（由 DBA 按实际用户名取消注释后执行）
-- ============================================================================
-- CREATE ROLE teamchat_app LOGIN PASSWORD '请替换为强密码';
-- REVOKE CREATE ON SCHEMA public FROM PUBLIC;
-- GRANT USAGE ON SCHEMA public TO teamchat_app;
-- GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO teamchat_app;
-- GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO teamchat_app;
-- ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO teamchat_app;
-- ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO teamchat_app;
