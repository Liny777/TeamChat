-- ============================================================================
-- TeamChat 内网生产最小初始化数据（幂等执行，不含任何演示工单/虚假积分）
-- 表前缀：team_work_
-- 显式传入时间戳，兼容手工 SQL 建表与 Alembic 迁移两条路径（检视 #13）
-- 使用前请按实际组织修改管理员与值班人 id / name / role_label
-- ============================================================================

BEGIN;

INSERT INTO public.team_work_users (
    id, name, role_label, is_admin, is_user_only, is_active, base_answers, base_manuals, created_at
)
VALUES
    ('u_admin', '系统管理员', '管理员 · 团队负责人', TRUE,  FALSE, TRUE, 0, 0, CURRENT_TIMESTAMP),
    ('u_duty',  '默认值班人', '值班工程师',         FALSE, FALSE, TRUE, 0, 0, CURRENT_TIMESTAMP)
ON CONFLICT (id) DO NOTHING;

INSERT INTO public.team_work_system_settings (
    id,
    duty_user_id,
    escalation_owner_id,
    escalation_backup_id,
    overload_threshold,
    escalate_minutes,
    ai_degrade_mode,
    updated_at
)
VALUES (
    1,
    'u_duty',
    'u_admin',
    'u_duty',
    3,
    30,
    'auto',
    CURRENT_TIMESTAMP
)
ON CONFLICT (id) DO NOTHING;

COMMIT;
