"""AI助手相关数据模型

包含：
- AIAssistantSession: AI 助手会话表（每个项目可有一个或多个会话）
- AIAssistantMessage: 会话消息表（用户/系统/AI/提案）
- AIAssistantEditLog: AI 修改日志表（记录 AI 对项目数据的修改，便于回滚）
"""
from sqlalchemy import Column, String, Text, DateTime, ForeignKey, Integer, Boolean
from sqlalchemy.sql import func
from app.database import Base
import uuid


def _uuid() -> str:
    return str(uuid.uuid4())


class AIAssistantSession(Base):
    """AI助手会话表 - 按项目隔离"""
    __tablename__ = "ai_assistant_sessions"

    id = Column(String(36), primary_key=True, default=_uuid)
    user_id = Column(String(100), nullable=False, index=True, comment="用户ID")
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True, comment="关联项目ID")
    title = Column(String(200), default="新会话", comment="会话标题")
    is_active = Column(Boolean, default=True, comment="是否为当前活跃会话")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")

    def __repr__(self):
        return f"<AIAssistantSession(id={self.id}, project_id={self.project_id})>"


class AIAssistantMessage(Base):
    """AI助手消息表"""
    __tablename__ = "ai_assistant_messages"

    id = Column(String(36), primary_key=True, default=_uuid)
    session_id = Column(String(36), ForeignKey("ai_assistant_sessions.id", ondelete="CASCADE"), nullable=False, index=True, comment="会话ID")
    role = Column(String(20), nullable=False, comment="角色: user/assistant/system/proposal")
    content = Column(Text, nullable=False, comment="消息内容")
    # 溯源：每条消息关联的检索来源
    citations_json = Column(Text, comment="引用来源(JSON): [{type, ref_id, ref_title, snippet, updated_at}]")
    # 提案载荷（仅 proposal 类型消息使用）
    proposal_json = Column(Text, comment="修改提案(JSON): {targets: [{scope, ref_id, ref_title, before, after, action}]}")
    # 元数据（模型、温度、耗时等）
    meta_json = Column(Text, comment="消息元数据(JSON)")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")

    def __repr__(self):
        return f"<AIAssistantMessage(id={self.id}, role={self.role})>"


class AIAssistantEditLog(Base):
    """AI助手修改日志 - 用于回滚"""
    __tablename__ = "ai_assistant_edit_logs"

    id = Column(String(36), primary_key=True, default=_uuid)
    user_id = Column(String(100), nullable=False, index=True, comment="用户ID")
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True, comment="项目ID")
    session_id = Column(String(36), ForeignKey("ai_assistant_sessions.id", ondelete="SET NULL"), nullable=True, comment="会话ID")
    message_id = Column(String(36), ForeignKey("ai_assistant_messages.id", ondelete="SET NULL"), nullable=True, comment="触发的消息ID")

    # 修改范围: project/outline/chapter/character/...
    scope = Column(String(50), nullable=False, comment="修改范围")
    # 目标对象ID（章节ID/角色ID/大纲ID/项目ID等）
    target_id = Column(String(36), nullable=False, index=True, comment="目标对象ID")
    target_title = Column(String(200), comment="目标对象标题")

    # 修改动作：update/delete/insert
    action = Column(String(20), nullable=False, comment="修改动作")

    # 改前/改后内容（JSON）
    before_json = Column(Text, comment="修改前内容(JSON)")
    after_json = Column(Text, comment="修改后内容(JSON)")

    # 操作说明
    description = Column(Text, comment="操作说明")
    is_rolled_back = Column(Boolean, default=False, comment="是否已回滚")
    rolled_back_at = Column(DateTime, comment="回滚时间")

    created_at = Column(DateTime, server_default=func.now(), comment="操作时间")

    def __repr__(self):
        return f"<AIAssistantEditLog(id={self.id}, scope={self.scope}, target_id={self.target_id})>"
