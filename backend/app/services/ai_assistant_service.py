"""AI 助手服务层

负责：
1. 检索/汇总项目全量数据（世界观/人物/势力/章节/大纲/伏笔/记忆等）
2. 调用真实的 AI 接口（与项目主页系统设置一致）
3. 生成对话应答与修改提案
4. 执行修改并写日志，支持回滚
5. 与项目原有数据零耦合对接：不修改原有业务接口
"""
from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select, or_, and_, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.logger import get_logger
from app.models import (
    AIAssistantEditLog,
    AIAssistantMessage,
    AIAssistantSession,
    Character,
    Chapter,
    Foreshadow,
    Outline,
    Project,
    StoryMemory,
)
from app.schemas.ai_assistant import (
    CitationItem,
    EditProposal,
    EditTarget,
)
from app.services.ai_service import (
    AIService,
    create_user_ai_service_with_mcp,
)

logger = get_logger(__name__)


# 支持的检索范围
SUPPORTED_SCOPES = [
    "project",
    "outline",
    "chapter",
    "character",
    "foreshadow",
    "memory",
]


class AIAssistantError(Exception):
    """AI助手通用异常"""
    pass


class AIAssistantConfigInvalid(AIAssistantError):
    """配置不可用"""
    pass


# ============================================================
# 1. 配置读取与校验
# ============================================================

async def load_user_settings_row(db: AsyncSession, user_id: str):
    """从数据库读取用户设置（与现有 settings.py 保持一致）"""
    from app.models.settings import Settings
    from app.config import settings as app_settings

    result = await db.execute(
        select(Settings).where(Settings.user_id == user_id)
    )
    settings = result.scalar_one_or_none()
    if settings:
        return settings

    # 首次访问，从 .env 同步默认
    settings = Settings(
        user_id=user_id,
        api_provider=app_settings.default_ai_provider,
        api_key=app_settings.openai_api_key or "",
        api_base_url=app_settings.openai_base_url or "",
        llm_model=app_settings.default_model,
        temperature=app_settings.default_temperature,
        max_tokens=app_settings.default_max_tokens,
    )
    db.add(settings)
    await db.commit()
    await db.refresh(settings)
    return settings


def build_ai_service(settings, user_id: str, db: AsyncSession) -> AIService:
    """根据用户设置创建 AI 服务实例（与 settings.py 逻辑一致）"""
    return create_user_ai_service_with_mcp(
        api_provider=settings.api_provider,
        api_key=settings.api_key,
        api_base_url=settings.api_base_url or "",
        model_name=settings.llm_model,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        user_id=user_id,
        db_session=db,
        system_prompt=settings.system_prompt,
        enable_mcp=False,  # AI 助手场景不启用 MCP 工具以避免行为不可控
    )


def validate_settings(settings) -> Tuple[bool, Optional[str], List[str]]:
    """校验配置可用性"""
    suggestions: List[str] = []
    if not settings:
        return False, "未找到配置，请前往系统设置填写", ["打开【系统设置 → AI接口配置】填写 API Key"]
    if not settings.api_key or settings.api_key.strip() == "":
        return False, "API Key 未配置", ["打开【系统设置 → AI接口配置】填写 API Key"]
    if not settings.llm_model or settings.llm_model.strip() == "":
        return False, "模型未选择", ["打开【系统设置 → AI接口配置】选择模型"]
    if not settings.api_provider:
        return False, "服务商未选择", ["打开【系统设置 → AI接口配置】选择服务商"]
    return True, None, suggestions


# ============================================================
# 2. 项目内容检索
# ============================================================

MAX_SNIPPET_LEN = 240


def _snippet(text: Optional[str], limit: int = MAX_SNIPPET_LEN) -> str:
    if not text:
        return ""
    text = str(text).strip().replace("\r\n", "\n")
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def _fmt_dt(dt: Optional[datetime]) -> Optional[str]:
    if not dt:
        return None
    try:
        return dt.isoformat(timespec="seconds")
    except Exception:
        return str(dt)


async def fetch_project_basic(db: AsyncSession, project_id: str) -> Dict[str, Any]:
    """获取项目基础信息"""
    row = (await db.execute(
        select(Project).where(Project.id == project_id)
    )).scalar_one_or_none()
    if not row:
        return {}
    return {
        "id": row.id,
        "title": row.title,
        "description": row.description,
        "theme": row.theme,
        "genre": row.genre,
        "world_time_period": row.world_time_period,
        "world_location": row.world_location,
        "world_atmosphere": row.world_atmosphere,
        "world_rules": row.world_rules,
        "target_words": row.target_words,
        "current_words": row.current_words,
        "narrative_perspective": row.narrative_perspective,
        "status": row.status,
        "outline_mode": row.outline_mode,
        "updated_at": _fmt_dt(row.updated_at),
    }


async def fetch_outlines(db: AsyncSession, project_id: str) -> List[Dict[str, Any]]:
    rows = (await db.execute(
        select(Outline).where(Outline.project_id == project_id).order_by(Outline.order_index.asc().nullslast(), Outline.created_at.asc())
    )).scalars().all()
    return [
        {
            "id": r.id,
            "title": r.title,
            "content": r.content,
            "summary": r.summary,
            "order_index": r.order_index,
            "updated_at": _fmt_dt(r.updated_at),
        }
        for r in rows
    ]


async def fetch_characters(db: AsyncSession, project_id: str) -> List[Dict[str, Any]]:
    rows = (await db.execute(
        select(Character).where(Character.project_id == project_id).order_by(Character.created_at.asc())
    )).scalars().all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "is_organization": r.is_organization,
            "role_type": r.role_type,
            "personality": r.personality,
            "background": r.background,
            "appearance": r.appearance,
            "organization_type": r.organization_type,
            "organization_purpose": r.organization_purpose,
            "current_state": r.current_state,
            "updated_at": _fmt_dt(r.updated_at),
        }
        for r in rows
    ]


async def fetch_chapters(db: AsyncSession, project_id: str, limit: int = 200) -> List[Dict[str, Any]]:
    rows = (await db.execute(
        select(Chapter)
        .where(Chapter.project_id == project_id)
        .order_by(Chapter.chapter_number.asc(), Chapter.sub_index.asc())
        .limit(limit)
    )).scalars().all()
    return [
        {
            "id": r.id,
            "chapter_number": r.chapter_number,
            "sub_index": r.sub_index,
            "title": r.title,
            "summary": r.summary,
            "content": r.content,
            "word_count": r.word_count,
            "status": r.status,
            "updated_at": _fmt_dt(r.updated_at),
        }
        for r in rows
    ]


async def fetch_foreshadows(db: AsyncSession, project_id: str) -> List[Dict[str, Any]]:
    rows = (await db.execute(
        select(Foreshadow)
        .where(Foreshadow.project_id == project_id)
        .order_by(Foreshadow.created_at.desc())
        .limit(200)
    )).scalars().all()
    items = []
    for r in rows:
        items.append({
            "id": r.id,
            "title": getattr(r, "title", None) or getattr(r, "name", ""),
            "content": getattr(r, "content", None) or getattr(r, "description", ""),
            "status": getattr(r, "status", None),
            "updated_at": _fmt_dt(getattr(r, "updated_at", None)),
        })
    return items


async def fetch_memories(db: AsyncSession, project_id: str) -> List[Dict[str, Any]]:
    rows = (await db.execute(
        select(StoryMemory)
        .where(StoryMemory.project_id == project_id)
        .order_by(StoryMemory.created_at.desc())
        .limit(80)
    )).scalars().all()
    return [
        {
            "id": r.id,
            "memory_type": getattr(r, "memory_type", None),
            "content": getattr(r, "content", None) or getattr(r, "summary", ""),
            "updated_at": _fmt_dt(getattr(r, "updated_at", None)),
        }
        for r in rows
    ]


# ============================================================
# 3. 文本检索 + 引用溯源
# ============================================================

def _score(text: str, query: str) -> int:
    if not text or not query:
        return 0
    text_low = text.lower()
    query_low = query.lower()
    score = 0
    for kw in _extract_keywords(query):
        if kw and kw in text_low:
            score += 2
    if query_low in text_low:
        score += 5
    return score


def _extract_keywords(query: str) -> List[str]:
    """极简中文/英文关键词切分"""
    if not query:
        return []
    # 去除标点
    q = re.sub(r"[\s,，。.?!？！、;；:：\"'“”‘’()()【】\[\]<>《》\-_/\\|+=*~`@#\$%\^&]+", " ", query)
    raw_tokens = [t.strip().lower() for t in q.split(" ") if t.strip()]
    keywords = []
    for t in raw_tokens:
        if len(t) <= 1:
            continue
        keywords.append(t)
    # 中文逐字切分（2字及以上）作为兜底
    cn_tokens = re.findall(r"[\u4e00-\u9fff]+", query)
    for t in cn_tokens:
        for i in range(len(t) - 1):
            keywords.append(t[i:i + 2])
    return list(dict.fromkeys(keywords))


async def search_project_content(
    db: AsyncSession,
    project_id: str,
    query: str,
    scope_filter: Optional[List[str]] = None,
    top_k: int = 8,
) -> Tuple[List[CitationItem], Dict[str, Any]]:
    """检索项目全量内容并返回溯源引用

    返回: (citations, context_brief_dict)
    """
    citations: List[CitationItem] = []
    context: Dict[str, Any] = {}

    scope_set = set([s.lower() for s in (scope_filter or SUPPORTED_SCOPES)])
    keywords = _extract_keywords(query)

    # Project
    if "project" in scope_set:
        proj = await fetch_project_basic(db, project_id)
        context["project"] = proj
        if proj:
            proj_text = " ".join(str(v) for v in proj.values() if v)
            score = _score(proj_text, query)
            if score > 0:
                citations.append(CitationItem(
                    type="project",
                    ref_id=proj.get("id"),
                    ref_title=proj.get("title") or "项目设定",
                    section="项目基础信息",
                    snippet=_snippet(proj.get("description") or proj.get("theme") or ""),
                    updated_at=proj.get("updated_at"),
                    is_draft=False,
                ))

    # Outlines
    if "outline" in scope_set:
        outlines = await fetch_outlines(db, project_id)
        context["outlines"] = [{"id": o["id"], "title": o["title"], "summary": o["summary"]} for o in outlines]
        scored = sorted(outlines, key=lambda o: _score(
            (o.get("title") or "") + " " + (o.get("summary") or "") + " " + (o.get("content") or ""), query), reverse=True)
        for o in scored[:3]:
            text = (o.get("summary") or o.get("content") or o.get("title") or "")
            if _score(text, query) > 0 or len(citations) < top_k:
                citations.append(CitationItem(
                    type="outline",
                    ref_id=o.get("id"),
                    ref_title=o.get("title") or "大纲",
                    section="大纲目录",
                    snippet=_snippet(text),
                    updated_at=o.get("updated_at"),
                    is_draft=False,
                ))

    # Characters
    if "character" in scope_set:
        characters = await fetch_characters(db, project_id)
        context["characters"] = [{"id": c["id"], "name": c["name"], "is_organization": c["is_organization"]} for c in characters]
        scored = sorted(characters, key=lambda c: _score(
            (c.get("name") or "") + " " + (c.get("personality") or "") + " " + (c.get("background") or ""), query), reverse=True)
        for c in scored[:3]:
            text = c.get("personality") or c.get("background") or c.get("name") or ""
            if _score(text, query) > 0 or len(citations) < top_k:
                citations.append(CitationItem(
                    type="character",
                    ref_id=c.get("id"),
                    ref_title=c.get("name") or "角色",
                    section="角色" if not c.get("is_organization") else "组织",
                    snippet=_snippet(text),
                    updated_at=c.get("updated_at"),
                    is_draft=False,
                ))

    # Chapters
    if "chapter" in scope_set:
        chapters = await fetch_chapters(db, project_id)
        context["chapters"] = [{"id": ch["id"], "chapter_number": ch["chapter_number"], "sub_index": ch["sub_index"], "title": ch["title"], "word_count": ch["word_count"]} for ch in chapters]
        scored = sorted(chapters, key=lambda ch: _score(
            (ch.get("title") or "") + " " + (ch.get("summary") or "") + " " + (ch.get("content") or ""), query), reverse=True)
        for ch in scored[:5]:
            text = ch.get("summary") or ch.get("content") or ch.get("title") or ""
            if _score(text, query) > 0 or len(citations) < top_k:
                is_draft = (ch.get("status") or "").lower() in ("draft", "草稿")
                citations.append(CitationItem(
                    type="chapter",
                    ref_id=ch.get("id"),
                    ref_title=ch.get("title") or f"第{ch.get('chapter_number')}章",
                    section=f"第{ch.get('chapter_number')}章" + (f"（{ch.get('sub_index')}）" if ch.get("sub_index") else ""),
                    snippet=_snippet(text),
                    updated_at=ch.get("updated_at"),
                    is_draft=is_draft,
                ))

    # Foreshadows
    if "foreshadow" in scope_set:
        fores = await fetch_foreshadows(db, project_id)
        context["foreshadows"] = [{"id": f["id"], "title": f["title"]} for f in fores]
        for f in fores[:3]:
            text = f.get("content") or f.get("title") or ""
            if _score(text, query) > 0:
                citations.append(CitationItem(
                    type="foreshadow",
                    ref_id=f.get("id"),
                    ref_title=f.get("title") or "伏笔",
                    section="伏笔管理",
                    snippet=_snippet(text),
                    updated_at=f.get("updated_at"),
                    is_draft=False,
                ))

    # Memories
    if "memory" in scope_set:
        mems = await fetch_memories(db, project_id)
        context["memories"] = [{"id": m["id"], "memory_type": m["memory_type"]} for m in mems]
        for m in mems[:3]:
            text = m.get("content") or ""
            if _score(text, query) > 0:
                citations.append(CitationItem(
                    type="memory",
                    ref_id=m.get("id"),
                    ref_title=f"长期记忆-{m.get('memory_type') or 'item'}",
                    section="长期记忆",
                    snippet=_snippet(text),
                    updated_at=m.get("updated_at"),
                    is_draft=False,
                ))

    # 去重 + 限 top_k
    seen = set()
    deduped: List[CitationItem] = []
    for c in citations:
        key = (c.type, c.ref_id)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(c)
    return deduped[:top_k], context


# ============================================================
# 4. Prompt 构建
# ============================================================

def build_chat_prompt(
    user_message: str,
    context: Dict[str, Any],
    citations: List[CitationItem],
) -> List[Dict[str, str]]:
    """构造对话 messages（system + user），强调按项目实际数据作答并附引用"""

    system_prompt = (
        "你是一个严谨的小说项目 AI 助手。职责：\n"
        "1) 严格基于【项目数据】中提供的真实内容回答用户问题。\n"
        "2) 如【项目数据】中无法找到答案，明确告知用户「项目中未找到相关信息」，不要编造。\n"
        "3) 在用户提出修改诉求时，给出【修改方案】但不要直接执行。\n"
        "4) 输出分两种：\n"
        "   - 普通回答：直接给出口语化、可读的中文回答。\n"
        "   - 修改方案：在文末另起一段，以 `<<<PROPOSAL_JSON>>>` 开头紧跟 JSON，"
        "JSON 结构必须为：\n"
        "     {\n"
        '       "summary": "一句话总结修改方案",\n'
        '       "targets": [\n'
        "         {\n"
        '           "scope": "project|outline|chapter|character|foreshadow|memory|writing_style|custom",\n'
        '           "action": "update|insert|delete",\n'
        '           "ref_id": "目标对象ID(更新/删除必填，新建留空)",\n'
        '           "ref_title": "对象标题/名称",\n'
        '           "section": "所在版块/章节号",\n'
        '           "before": 修改前内容(可空)，\n'
        '           "after": 修改后内容(更新/新建必填)，\n'
        '           "description": "本次修改的简要说明"\n'
        "         }\n"
        "       ],\n"
        '       "warnings": ["风险提示"]\n'
        "     }\n"
        "   - 如果没有修改意图，不要输出 `<<<PROPOSAL_JSON>>>` 段。\n"
        "5) 涉及项目设定/人物/章节等内容时，请引用对应字段；用户后续可基于引用定位原文。"
    )

    # 把 context 序列化为紧凑 JSON
    try:
        context_json = json.dumps(context, ensure_ascii=False, default=str)
    except Exception:
        context_json = str(context)
    # 截断过长的上下文，避免爆 token
    if len(context_json) > 30000:
        context_json = context_json[:30000] + "…(已截断)"

    citations_lines = []
    for c in citations:
        citations_lines.append(
            f"- [{c.type}] 《{c.ref_title}》 section={c.section or '-'} ref_id={c.ref_id or '-'} draft={c.is_draft}: {c.snippet}"
        )
    citations_text = "\n".join(citations_lines) if citations_lines else "（无强相关引用）"

    user_prompt = (
        f"【项目数据(精简摘要)】\n{context_json}\n\n"
        f"【命中引用(用于溯源)】\n{citations_text}\n\n"
        f"【用户问题】\n{user_message}\n\n"
        f"请基于上述项目数据作答；如包含修改意图，请按要求在文末输出 `<<<PROPOSAL_JSON>>>` 段。"
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def split_answer_and_proposal(ai_text: str) -> Tuple[str, Optional[EditProposal]]:
    """从 AI 输出中切分正文与修改提案 JSON"""
    if not ai_text:
        return "", None
    marker = "<<<PROPOSAL_JSON>>>"
    idx = ai_text.find(marker)
    if idx < 0:
        return ai_text.strip(), None
    answer = ai_text[:idx].strip()
    raw = ai_text[idx + len(marker):].strip()
    # 提取 JSON 块（兼容尾部多余字符）
    json_match = re.search(r"\{[\s\S]*\}", raw)
    if not json_match:
        return answer, None
    try:
        data = json.loads(json_match.group(0))
        targets = []
        for t in data.get("targets") or []:
            try:
                targets.append(EditTarget(
                    scope=t.get("scope") or "custom",
                    action=t.get("action") or "update",
                    ref_id=t.get("ref_id"),
                    ref_title=t.get("ref_title") or "未命名",
                    section=t.get("section"),
                    before=t.get("before"),
                    after=t.get("after"),
                    description=t.get("description"),
                ))
            except Exception as e:
                logger.warning(f"解析修改目标失败: {e}; raw={t}")
        return answer, EditProposal(
            summary=data.get("summary") or "",
            targets=targets,
            warnings=data.get("warnings") or [],
        )
    except Exception as e:
        logger.warning(f"解析PROPOSAL_JSON失败: {e}")
        return answer, None


# ============================================================
# 5. 修改执行（apply）与回滚（rollback）
# ============================================================

def _now_iso() -> str:
    return datetime.utcnow().isoformat(timespec="seconds")


async def apply_proposal(
    db: AsyncSession,
    user_id: str,
    project_id: str,
    session_id: str,
    message_id: str,
    proposal: EditProposal,
) -> List[Dict[str, Any]]:
    """执行修改提案；写入日志；返回每个 target 的执行结果"""
    results: List[Dict[str, Any]] = []

    for t in proposal.targets:
        try:
            log_entry = AIAssistantEditLog(
                user_id=user_id,
                project_id=project_id,
                session_id=session_id,
                message_id=message_id,
                scope=t.scope,
                target_id=t.ref_id or "",
                target_title=t.ref_title,
                action=t.action,
                before_json=json.dumps(t.before, ensure_ascii=False, default=str) if t.before is not None else None,
                after_json=json.dumps(t.after, ensure_ascii=False, default=str) if t.after is not None else None,
                description=t.description,
            )

            if t.scope == "project":
                res = await _apply_to_project(db, t)
            elif t.scope == "outline":
                res = await _apply_to_outline(db, t)
            elif t.scope == "chapter":
                res = await _apply_to_chapter(db, t)
            elif t.scope == "character":
                res = await _apply_to_character(db, t)
            elif t.scope == "foreshadow":
                res = await _apply_to_foreshadow(db, t)
            else:
                # 自定义暂不落库
                res = {"success": True, "note": "已记录到日志（自定义范围未落库）"}

            log_entry.target_id = log_entry.target_id or (res.get("target_id") or "")
            db.add(log_entry)
            await db.commit()
            await db.refresh(log_entry)
            results.append({
                "scope": t.scope,
                "action": t.action,
                "ref_id": log_entry.target_id,
                "ref_title": t.ref_title,
                "success": res.get("success", True),
                "log_id": log_entry.id,
                "error": res.get("error"),
            })
        except Exception as e:
            logger.error(f"应用修改失败 scope={t.scope} ref={t.ref_id}: {e}")
            results.append({
                "scope": t.scope,
                "action": t.action,
                "ref_id": t.ref_id,
                "ref_title": t.ref_title,
                "success": False,
                "log_id": None,
                "error": str(e),
            })
    return results


def _coerce_after(value: Any) -> Dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return {"content": value}
    return {"value": value}


async def _apply_to_project(db: AsyncSession, t: EditTarget) -> Dict[str, Any]:
    after = _coerce_after(t.after)
    row = None
    if t.ref_id:
        row = (await db.execute(select(Project).where(Project.id == t.ref_id))).scalar_one_or_none()
    if not row:
        return {"success": False, "error": "项目不存在"}
    # 允许更新的字段
    allowed = {
        "title", "description", "theme", "genre", "target_words",
        "world_time_period", "world_location", "world_atmosphere", "world_rules",
        "narrative_perspective", "chapter_count",
    }
    for k, v in after.items():
        if k in allowed:
            setattr(row, k, v)
    await db.commit()
    return {"success": True, "target_id": row.id}


async def _apply_to_outline(db: AsyncSession, t: EditTarget) -> Dict[str, Any]:
    after = _coerce_after(t.after)
    if t.action == "insert":
        # 必须有 project_id（按上下文推断或要求传入）
        project_id = after.get("project_id")
        if not project_id:
            return {"success": False, "error": "新增大纲需要提供 project_id"}
        row = Outline(
            project_id=project_id,
            title=after.get("title") or t.ref_title or "新大纲",
            content=after.get("content", ""),
            summary=after.get("summary", ""),
        )
        db.add(row)
        await db.commit()
        await db.refresh(row)
        return {"success": True, "target_id": row.id}
    if not t.ref_id:
        return {"success": False, "error": "缺少大纲ID"}
    row = (await db.execute(select(Outline).where(Outline.id == t.ref_id))).scalar_one_or_none()
    if not row:
        return {"success": False, "error": "大纲不存在"}
    if t.action == "delete":
        await db.delete(row)
        await db.commit()
        return {"success": True, "target_id": t.ref_id}
    allowed = {"title", "content", "summary"}
    for k, v in after.items():
        if k in allowed:
            setattr(row, k, v)
    await db.commit()
    return {"success": True, "target_id": row.id}


async def _apply_to_chapter(db: AsyncSession, t: EditTarget) -> Dict[str, Any]:
    after = _coerce_after(t.after)
    if not t.ref_id:
        return {"success": False, "error": "缺少章节ID"}
    row = (await db.execute(select(Chapter).where(Chapter.id == t.ref_id))).scalar_one_or_none()
    if not row:
        return {"success": False, "error": "章节不存在"}
    if t.action == "delete":
        await db.delete(row)
        await db.commit()
        return {"success": True, "target_id": t.ref_id}
    allowed = {"title", "content", "summary"}
    for k, v in after.items():
        if k in allowed:
            setattr(row, k, v)
    if "content" in after and after["content"] is not None:
        try:
            row.word_count = len(str(after["content"]))
        except Exception:
            pass
    await db.commit()
    return {"success": True, "target_id": row.id}


async def _apply_to_character(db: AsyncSession, t: EditTarget) -> Dict[str, Any]:
    after = _coerce_after(t.after)
    if not t.ref_id:
        return {"success": False, "error": "缺少角色ID"}
    row = (await db.execute(select(Character).where(Character.id == t.ref_id))).scalar_one_or_none()
    if not row:
        return {"success": False, "error": "角色不存在"}
    if t.action == "delete":
        await db.delete(row)
        await db.commit()
        return {"success": True, "target_id": t.ref_id}
    allowed = {
        "name", "age", "gender", "role_type", "personality", "background",
        "appearance", "organization_type", "organization_purpose",
    }
    for k, v in after.items():
        if k in allowed:
            setattr(row, k, v)
    await db.commit()
    return {"success": True, "target_id": row.id}


async def _apply_to_foreshadow(db: AsyncSession, t: EditTarget) -> Dict[str, Any]:
    after = _coerce_after(t.after)
    if not t.ref_id:
        return {"success": False, "error": "缺少伏笔ID"}
    row = (await db.execute(select(Foreshadow).where(Foreshadow.id == t.ref_id))).scalar_one_or_none()
    if not row:
        return {"success": False, "error": "伏笔不存在"}
    if t.action == "delete":
        await db.delete(row)
        await db.commit()
        return {"success": True, "target_id": t.ref_id}
    # 不同版本字段名可能不同（title/name, content/description），按存在的字段更新
    if hasattr(row, "title"):
        if "title" in after:
            row.title = after["title"]
    if hasattr(row, "name") and not getattr(row, "title", None):
        if "title" in after:
            row.name = after["title"]
    if hasattr(row, "content") and "content" in after:
        row.content = after["content"]
    elif hasattr(row, "description") and "content" in after:
        row.description = after["content"]
    await db.commit()
    return {"success": True, "target_id": t.ref_id}


async def rollback_log(db: AsyncSession, user_id: str, log_id: str) -> Dict[str, Any]:
    """回滚单条 AI 修改日志"""
    log = (await db.execute(
        select(AIAssistantEditLog).where(
            AIAssistantEditLog.id == log_id,
            AIAssistantEditLog.user_id == user_id,
        )
    )).scalar_one_or_none()
    if not log:
        return {"success": False, "error": "日志不存在或无权访问"}
    if log.is_rolled_back:
        return {"success": False, "error": "该修改已回滚过"}

    try:
        before = json.loads(log.before_json) if log.before_json else None
    except Exception:
        before = log.before_json

    if log.action == "delete":
        # 回滚删除 = 重新插入（仅在 before 含目标ID时尝试）
        # 为简化，此处不支持"恢复已删除"操作
        log.is_rolled_back = True
        log.rolled_back_at = datetime.utcnow()
        await db.commit()
        return {"success": False, "error": "删除操作不支持回滚"}

    target_t = EditTarget(
        scope=log.scope,
        action="update",
        ref_id=log.target_id,
        ref_title=log.target_title or "",
        after=before,
    )
    if log.scope == "project":
        res = await _apply_to_project(db, target_t)
    elif log.scope == "outline":
        res = await _apply_to_outline(db, target_t)
    elif log.scope == "chapter":
        res = await _apply_to_chapter(db, target_t)
    elif log.scope == "character":
        res = await _apply_to_character(db, target_t)
    elif log.scope == "foreshadow":
        res = await _apply_to_foreshadow(db, target_t)
    else:
        res = {"success": False, "error": "未支持的回滚范围"}

    if res.get("success"):
        log.is_rolled_back = True
        log.rolled_back_at = datetime.utcnow()
        await db.commit()
    return {
        "success": res.get("success", False),
        "error": res.get("error"),
        "restored_to": log.target_title,
    }
