"""AI routing, published-only search, 60s circuit breaker, and sandbox stub."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import KnowledgeDoc, ResponsibilityModule

# Keyword rules aligned with prototype src/routing.js
MODULE_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("R1.1", ("告警接管", "巡检", "根因", "定界", "warroom", "自动恢复", "诊断五步法")),
    ("R2.1", ("multica", "共享 agent", "分享 agent", "团队协作", "工作空间")),
    ("R2.2", ("welink", "群聊", "机器人", "身份绑定")),
    ("R2.3", ("openops", "工作台", "登录", "账号权限", "页面交互")),
    ("R3.1", ("dsh", "桌面端", "桌面客户端", "客户端", "插件市场", "自动更新", "启动失败", "系统托盘")),
    ("R4.1", ("人工确认", "hitl", "上下文长度", "任务编排", "调用工具", "推理循环", "agent 执行")),
    ("R4.2", ("沙箱", "sandbox", "并发配额", "资源配额", "异步任务", "回调")),
    ("R5.1", ("mcp 注册", "注册中心", "技能发布", "准入检测", "资产治理", "资产中心")),
    ("R5.2", ("记忆", "召回", "自进化", "skill 自进化")),
    ("R6.1", ("mcp", "日志检索", "日志查询", "apm", "变更查询", "诊断工具")),
    ("R7.1", ("token", "大模型网关", "模型网关", "限流", "熔断", "用量统计", "模型接入")),
    ("R8.1", ("umodel", "拓扑", "上下游", "spl", "观测对象", "数据同步")),
    ("R9.1", ("opsbench", "评测", "基准数据集", "回归测试", "对比实验", "失败样本")),
]


class AICircuitBreaker:
    """In-process circuit breaker: trips for ``open_seconds`` after consecutive failures."""

    def __init__(self, failure_threshold: int = 3, open_seconds: int = 60) -> None:
        self.failure_threshold = failure_threshold
        self.open_seconds = open_seconds
        self.consecutive_failures = 0
        self.open_until: float = 0.0

    def is_open(self, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        return t < self.open_until

    def record_success(self) -> None:
        self.consecutive_failures = 0
        self.open_until = 0.0

    def record_failure(self, now: float | None = None) -> None:
        t = time.monotonic() if now is None else now
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.open_until = t + self.open_seconds

    def reset(self) -> None:
        self.consecutive_failures = 0
        self.open_until = 0.0

    def status(self) -> dict:
        remaining = max(0.0, self.open_until - time.monotonic())
        return {
            "open": remaining > 0,
            "consecutive_failures": self.consecutive_failures,
            "open_remaining_seconds": round(remaining, 1),
        }


settings = get_settings()
circuit_breaker = AICircuitBreaker(
    failure_threshold=settings.ai_circuit_failure_threshold,
    open_seconds=settings.ai_circuit_open_seconds,
)


class AIModelUnavailableError(RuntimeError):
    """Raised when the upstream LLM provider times out or fails."""


@dataclass
class AIClassifyResult:
    module_id: str | None
    confidence: str
    answer_text: str | None
    citations: list[dict]
    sandbox_used: bool = False


async def _simulate_model_call(
    question: str,
    db: AsyncSession | None = None,
) -> str | None:
    """Deterministic local classifier validated against actual DB modules (review #12).

    Never returns a module ID that does not exist in ``responsibility_modules``.
    """
    q_lower = question.lower()
    best_mod: str | None = None
    best_hits = 0

    existing_mods: dict[str, ResponsibilityModule] = {}
    if db is not None:
        rows = (await db.execute(select(ResponsibilityModule))).scalars().all()
        existing_mods = {m.id: m for m in rows}
        if not existing_mods:
            return None

    for mod_id, keywords in MODULE_KEYWORDS:
        if db is not None and mod_id not in existing_mods:
            continue
        hits = sum(1 for kw in keywords if kw in q_lower)
        if hits > best_hits:
            best_hits = hits
            best_mod = mod_id

    if best_mod is None and existing_mods:
        # Dynamic fallback: match actual module titles/descriptions created by admin
        for m in existing_mods.values():
            if m.title and m.title.lower() in q_lower:
                return m.id
    return best_mod


async def search_published_knowledge(
    db: AsyncSession,
    question: str,
    module_id: str | None = None,
    limit: int = 3,
) -> list[dict]:
    """Search ONLY published knowledge docs (never screenshots, never drafts).

    Review #8: filters by ``is_published=True`` and checks ``source_acl_json``
    before returning any citation.
    """
    stmt = select(KnowledgeDoc).where(KnowledgeDoc.is_published.is_(True))
    if module_id:
        stmt = stmt.where(KnowledgeDoc.module_id == module_id)
    docs = (await db.execute(stmt)).scalars().all()

    q_lower = question.lower()
    scored: list[tuple[int, KnowledgeDoc]] = []
    for doc in docs:
        acl = json.loads(doc.source_acl_json or '{"scope": "public"}')
        if acl.get("scope", "public") != "public":
            # Unknown or restricted scope is skipped until real ACL integration lands.
            continue
        tags = json.loads(doc.tags_json or "[]")
        score = 0
        if doc.title.lower() in q_lower or q_lower in doc.title.lower():
            score += 5
        for tag in tags:
            if tag.lower() in q_lower:
                score += 2
        # Overlap on short CJK/latin tokens
        for token in [t for t in q_lower.replace("？", " ").replace("?", " ").split() if len(t) >= 2]:
            if token in doc.title.lower() or token in doc.body.lower():
                score += 1
        if score > 0:
            scored.append((score, doc))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        {
            "doc_id": doc.id,
            "module_id": doc.module_id,
            "doc_type": doc.doc_type,
            "title": doc.title,
            "wiki_url": doc.wiki_url,
            "doc_version": doc.doc_version,
            "permission_version": doc.permission_version,
            "excerpt": (doc.body or "")[:140],
        }
        for _, doc in scored[:limit]
    ]


async def classify_module(
    db: AsyncSession,
    question: str,
) -> str | None:
    """Classify module against existing DB responsibility modules only (review #12)."""
    try:
        try:
            module_id = await _simulate_model_call(question, db=db)
        except TypeError:
            # Support monkeypatched single-arg stub functions in unit tests
            module_id = await _simulate_model_call(question)  # type: ignore[call-arg]
    except Exception as exc:
        circuit_breaker.record_failure()
        raise AIModelUnavailableError(str(exc)) from exc

    circuit_breaker.record_success()
    if module_id:
        exists = await db.get(ResponsibilityModule, module_id)
        if exists is None:
            return None
    return module_id


async def classify_and_answer(
    db: AsyncSession,
    question: str,
    *,
    preset_module_id: str | None = None,
) -> AIClassifyResult:
    """Run AI routing (if no preset) + published-only citation search.

    - Preset ``module_id`` still runs published-only knowledge search (review #11).
    - Raises ``AIModelUnavailableError`` when the model call fails (updates 60s breaker).
    """
    module_id = preset_module_id
    if module_id is None:
        module_id = await classify_module(db, question)

    citations = await search_published_knowledge(db, question, module_id=module_id)
    confidence = "high" if module_id else "none"
    answer_text = None
    if citations:
        top = citations[0]
        if top["doc_type"] == "manual" and top["wiki_url"]:
            answer_text = f"参考已发布 Wiki 手册《{top['title']}》：{top['wiki_url']}"
        else:
            answer_text = f"参考已发布问答《{top['title']}》：{top['excerpt']}"
    return AIClassifyResult(
        module_id=module_id,
        confidence=confidence,
        answer_text=answer_text,
        citations=citations,
        sandbox_used=False,
    )


def query_sandbox_stub(uds_path: str | None = None) -> dict:
    """Placeholder showing same-host UDS contract for read-only code sandbox (review #9)."""
    path = uds_path or get_settings().sandbox_uds_path
    return {
        "mode": "uds_ro_stub",
        "uds_path": path,
        "available": False,
        "detail": "沙箱容器以 --network none + :ro 快照挂载，Phase 3 接入真实只读 RPC",
    }
