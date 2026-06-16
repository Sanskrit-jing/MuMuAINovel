"""全局 AI 助手 API

提供：
- 配置校验
- 会话管理
- 对话问答（基于项目全量数据 + 真实 AI 接口）
- 修改提案 + 应用 + 回滚
- 修改日志
"""
from __future__ import annotations

import json
import time
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, update

from app.database import get_db
from app.logger import get_logger
from app.user_manager import User
from app.models import (
    AIAssistantEditLog,
    AIAssistantMessage,
    AIAssistantSession,
    Project,
)
from app.schemas.ai_assistant import (
    AIAssistantApplyRequest,
    AIAssistantApplyResponse,
    AIAssistantApplyResultItem,
    AIAssistantChatRequest,
    AIAssistantChatResponse,
    AIAssistantConfigCheckResponse,
    AIAssistantEditLogItem,
    AIAssistantEditLogListResponse,
    AIAssistantMessageListResponse,
    AIAssistantMessageResponse,
    AIAssistantRollbackRequest,
    AIAssistantRollbackResponse,
    AIAssistantSessionCreate,
    AIAssistantSessionListResponse,
    AIAssistantSessionResponse,
    CitationItem,
    EditProposal,
)
from app.services.ai_assistant_service import (
    AIAssistantConfigInvalid,
    apply_proposal,
    build_ai_service,
    build_chat_prompt,
    load_user_settings_row,
    rollback_log,
    search_project_content,
    split_answer_and_proposal,
    validate_settings,
)

logger = get_logger(__name__)
router = APIRouter(prefix="/ai-assistant", tags=["全局AI助手"])


def _require_login(request: Request) -> User:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="需要登录")
    return user


async def _verify_project_owner(db: AsyncSession, user_id: str, project_id: str) -> Project:
    row = (await db.execute(
        select(Project).where(Project.id == project_id, Project.user_id == user_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="项目不存在或无权访问")
    return row


async def _get_or_create_session(
    db: AsyncSession,
    user_id: str,
    project_id: str,
    session_id: Optional[str] = None,
) -> AIAssistantSession:
    if session_id:
        row = (await db.execute(
            select(AIAssistantSession).where(
                AIAssistantSession.id == session_id,
                AIAssistantSession.user_id == user_id,
                AIAssistantSession.project_id == project_id,
            )
        )).scalar_one_or_none()
        if row:
            return row
    # 找该项目最近的一个 session
    row = (await db.execute(
        select(AIAssistantSession)
        .where(AIAssistantSession.user_id == user_id, AIAssistantSession.project_id == project_id)
        .order_by(desc(AIAssistantSession.updated_at))
        .limit(1)
    )).scalar_one_or_none()
    if row:
        return row
    # 没有则创建
    row = AIAssistantSession(user_id=user_id, project_id=project_id, title="新会话", is_active=True)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


def _message_to_response(msg: AIAssistantMessage) -> AIAssistantMessageResponse:
    citations: List[CitationItem] = []
    proposal: Optional[EditProposal] = None
    meta = None
    try:
        if msg.citations_json:
            raw = json.loads(msg.citations_json)
            for c in raw:
                try:
                    citations.append(CitationItem(**c))
                except Exception:
                    continue
    except Exception:
        citations = []
    try:
        if msg.proposal_json:
            data = json.loads(msg.proposal_json)
            from app.schemas.ai_assistant import EditTarget
            targets = [EditTarget(**t) for t in data.get("targets", []) if isinstance(t, dict)]
            proposal = EditProposal(
                summary=data.get("summary", ""),
                targets=targets,
                warnings=data.get("warnings", []),
            )
    except Exception:
        proposal = None
    try:
        if msg.meta_json:
            meta = json.loads(msg.meta_json)
    except Exception:
        meta = None
    return AIAssistantMessageResponse(
        id=msg.id,
        session_id=msg.session_id,
        role=msg.role,
        content=msg.content,
        citations=citations,
        proposal=proposal,
        meta=meta,
        created_at=msg.created_at,
    )


# ============================================================
# 配置校验
# ============================================================

@router.get("/config-check", response_model=AIAssistantConfigCheckResponse)
async def config_check(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user = _require_login(request)
    settings = await load_user_settings_row(db, user.user_id)
    ok, err, suggestions = validate_settings(settings)
    return AIAssistantConfigCheckResponse(
        available=ok,
        provider=settings.api_provider if settings else None,
        model=settings.llm_model if settings else None,
        base_url=settings.api_base_url if settings else None,
        error=err,
        suggestions=suggestions,
    )


# ============================================================
# 会话管理
# ============================================================

@router.get("/sessions", response_model=AIAssistantSessionListResponse)
async def list_sessions(
    request: Request,
    project_id: str,
    db: AsyncSession = Depends(get_db),
):
    user = _require_login(request)
    await _verify_project_owner(db, user.user_id, project_id)
    rows = (await db.execute(
        select(AIAssistantSession)
        .where(AIAssistantSession.user_id == user.user_id, AIAssistantSession.project_id == project_id)
        .order_by(desc(AIAssistantSession.updated_at))
    )).scalars().all()
    items = [AIAssistantSessionResponse.model_validate(r) for r in rows]
    return AIAssistantSessionListResponse(total=len(items), items=items)


@router.post("/sessions", response_model=AIAssistantSessionResponse)
async def create_session(
    data: AIAssistantSessionCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user = _require_login(request)
    await _verify_project_owner(db, user.user_id, data.project_id)
    row = AIAssistantSession(user_id=user.user_id, project_id=data.project_id, title=data.title or "新会话")
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return AIAssistantSessionResponse.model_validate(row)


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user = _require_login(request)
    row = (await db.execute(
        select(AIAssistantSession).where(
            AIAssistantSession.id == session_id,
            AIAssistantSession.user_id == user.user_id,
        )
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="会话不存在")
    await db.delete(row)
    await db.commit()
    return {"success": True, "message": "会话已删除"}


# ============================================================
# 消息列表
# ============================================================

@router.get("/messages", response_model=AIAssistantMessageListResponse)
async def list_messages(
    request: Request,
    session_id: str,
    limit: int = 200,
    db: AsyncSession = Depends(get_db),
):
    user = _require_login(request)
    sess = (await db.execute(
        select(AIAssistantSession).where(
            AIAssistantSession.id == session_id,
            AIAssistantSession.user_id == user.user_id,
        )
    )).scalar_one_or_none()
    if not sess:
        raise HTTPException(status_code=404, detail="会话不存在")
    rows = (await db.execute(
        select(AIAssistantMessage)
        .where(AIAssistantMessage.session_id == session_id)
        .order_by(AIAssistantMessage.created_at.asc())
        .limit(limit)
    )).scalars().all()
    items = [_message_to_response(r) for r in rows]
    return AIAssistantMessageListResponse(total=len(items), items=items)


# ============================================================
# 对话
# ============================================================

@router.post("/chat", response_model=AIAssistantChatResponse)
async def chat(
    data: AIAssistantChatRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user = _require_login(request)
    await _verify_project_owner(db, user.user_id, data.project_id)

    # 配置校验
    settings = await load_user_settings_row(db, user.user_id)
    ok, err, _ = validate_settings(settings)
    if not ok:
        raise HTTPException(status_code=400, detail=err or "AI 配置不可用")

    # 会话
    session = await _get_or_create_session(db, user.user_id, data.project_id, data.session_id)

    # 检索 + 构造上下文
    citations, context = await search_project_content(
        db, data.project_id, data.user_message, data.scope_filter
    )
    messages = build_chat_prompt(data.user_message, context, citations)

    # 写用户消息
    user_msg = AIAssistantMessage(
        session_id=session.id,
        role="user",
        content=data.user_message,
        citations_json=json.dumps([c.model_dump() for c in citations], ensure_ascii=False, default=str),
    )
    db.add(user_msg)
    await db.commit()
    await db.refresh(user_msg)

    # 调真实 AI
    ai_service = build_ai_service(settings, user.user_id, db)
    start_ts = time.time()
    try:
        raw = await ai_service.generate_text(
            prompt=messages[-1]["content"],
            provider=settings.api_provider,
            model=settings.llm_model,
            temperature=settings.temperature,
            max_tokens=settings.max_tokens,
            system_prompt=messages[0]["content"],
            auto_mcp=False,
        )
    except Exception as e:
        logger.error(f"AI助手调用失败: {e}")
        raise HTTPException(status_code=502, detail=f"调用AI接口失败: {e}")
    elapsed_ms = int((time.time() - start_ts) * 1000)
    if not isinstance(raw, str):
        raw = json.dumps(raw, ensure_ascii=False, default=str)

    answer, proposal = split_answer_and_proposal(raw)

    # 写助手消息
    meta = {
        "provider": settings.api_provider,
        "model": settings.llm_model,
        "elapsed_ms": elapsed_ms,
    }
    asst_msg = AIAssistantMessage(
        session_id=session.id,
        role="assistant",
        content=answer,
        citations_json=json.dumps([c.model_dump() for c in citations], ensure_ascii=False, default=str),
        proposal_json=json.dumps(proposal.model_dump(), ensure_ascii=False, default=str) if proposal else None,
        meta_json=json.dumps(meta, ensure_ascii=False),
    )
    db.add(asst_msg)
    # 触发会话 updated_at
    await db.execute(
        update(AIAssistantSession)
        .where(AIAssistantSession.id == session.id)
        .values(updated_at=asst_msg.created_at or user_msg.created_at)
    )
    await db.commit()
    await db.refresh(asst_msg)

    return AIAssistantChatResponse(
        session_id=session.id,
        user_message_id=user_msg.id,
        assistant_message_id=asst_msg.id,
        answer=answer,
        citations=citations,
        proposal=proposal,
        used_config=meta,
    )


# ============================================================
# 应用修改
# ============================================================

@router.post("/apply", response_model=AIAssistantApplyResponse)
async def apply_edits(
    data: AIAssistantApplyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user = _require_login(request)
    if not data.confirm:
        raise HTTPException(status_code=400, detail="必须显式 confirm=true 才可执行修改")

    msg = (await db.execute(
        select(AIAssistantMessage).where(AIAssistantMessage.id == data.message_id)
    )).scalar_one_or_none()
    if not msg or not msg.proposal_json:
        raise HTTPException(status_code=404, detail="消息不存在或不含修改提案")
    if msg.role != "assistant":
        raise HTTPException(status_code=400, detail="只能应用助手消息中的提案")

    sess = (await db.execute(
        select(AIAssistantSession).where(AIAssistantSession.id == msg.session_id)
    )).scalar_one_or_none()
    if not sess or sess.user_id != user.user_id:
        raise HTTPException(status_code=403, detail="无权访问该会话")

    try:
        data_obj = json.loads(msg.proposal_json)
        from app.schemas.ai_assistant import EditTarget
        targets = [EditTarget(**t) for t in data_obj.get("targets", []) if isinstance(t, dict)]
        proposal = EditProposal(
            summary=data_obj.get("summary", ""),
            targets=targets,
            warnings=data_obj.get("warnings", []),
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"提案解析失败: {e}")

    if not proposal.targets:
        return AIAssistantApplyResponse(success=True, results=[], message="无可执行的目标")

    results = await apply_proposal(
        db, user.user_id, sess.project_id, sess.id, msg.id, proposal
    )
    success_count = sum(1 for r in results if r.get("success"))
    return AIAssistantApplyResponse(
        success=success_count == len(results),
        results=[AIAssistantApplyResultItem(**r) for r in results],
        message=f"完成 {success_count}/{len(results)} 项修改，详见修改日志",
    )


# ============================================================
# 回滚
# ============================================================

@router.post("/rollback", response_model=AIAssistantRollbackResponse)
async def rollback(
    data: AIAssistantRollbackRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user = _require_login(request)
    res = await rollback_log(db, user.user_id, data.log_id)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error") or "回滚失败")
    return AIAssistantRollbackResponse(
        success=True,
        message="已回滚到修改前",
        restored_to=res.get("restored_to"),
    )


# ============================================================
# 修改日志
# ============================================================

@router.get("/edit-logs", response_model=AIAssistantEditLogListResponse)
async def list_edit_logs(
    request: Request,
    project_id: str,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
):
    user = _require_login(request)
    await _verify_project_owner(db, user.user_id, project_id)
    rows = (await db.execute(
        select(AIAssistantEditLog)
        .where(
            AIAssistantEditLog.user_id == user.user_id,
            AIAssistantEditLog.project_id == project_id,
        )
        .order_by(desc(AIAssistantEditLog.created_at))
        .limit(limit)
    )).scalars().all()
    items = []
    for r in rows:
        items.append(AIAssistantEditLogItem(
            id=r.id,
            project_id=r.project_id,
            session_id=r.session_id,
            scope=r.scope,
            target_id=r.target_id,
            target_title=r.target_title,
            action=r.action,
            description=r.description,
            is_rolled_back=r.is_rolled_back,
            rolled_back_at=r.rolled_back_at.isoformat(timespec="seconds") if r.rolled_back_at else None,
            created_at=r.created_at,
        ))
    return AIAssistantEditLogListResponse(total=len(items), items=items)
