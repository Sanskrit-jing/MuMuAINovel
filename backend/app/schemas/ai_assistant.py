"""AI助手相关 Pydantic Schemas"""
from typing import List, Optional, Dict, Any, Literal
from pydantic import BaseModel, Field
from datetime import datetime


# ========== 会话相关 ==========

class AIAssistantSessionCreate(BaseModel):
    project_id: str
    title: Optional[str] = "新会话"


class AIAssistantSessionResponse(BaseModel):
    id: str
    user_id: str
    project_id: str
    title: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class AIAssistantSessionListResponse(BaseModel):
    total: int
    items: List[AIAssistantSessionResponse]


# ========== 消息相关 ==========

class CitationItem(BaseModel):
    """引用/溯源条目"""
    type: str = Field(..., description="来源类型: project/outline/chapter/character/foreshadow/memory/custom")
    ref_id: Optional[str] = Field(None, description="关联对象ID")
    ref_title: str = Field(..., description="关联对象标题")
    section: Optional[str] = Field(None, description="所在版块/章节号")
    snippet: Optional[str] = Field(None, description="原文片段")
    updated_at: Optional[str] = Field(None, description="最后编辑时间")
    is_draft: Optional[bool] = Field(False, description="是否为未保存草稿")


class EditTarget(BaseModel):
    """单个修改目标"""
    scope: Literal["project", "outline", "chapter", "character", "foreshadow", "memory", "writing_style", "custom"]
    action: Literal["update", "insert", "delete"] = "update"
    ref_id: Optional[str] = Field(None, description="目标对象ID（update/delete 必填）")
    ref_title: str = Field(..., description="目标对象标题")
    section: Optional[str] = Field(None, description="所在版块/章节号")
    before: Optional[Any] = Field(None, description="修改前内容（用于回滚）")
    after: Optional[Any] = Field(None, description="修改后内容")
    description: Optional[str] = Field(None, description="修改说明")


class EditProposal(BaseModel):
    """修改提案"""
    summary: str = Field(..., description="修改方案摘要")
    targets: List[EditTarget] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list, description="风险提示")


class AIAssistantMessageResponse(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    citations: List[CitationItem] = Field(default_factory=list)
    proposal: Optional[EditProposal] = None
    meta: Optional[Dict[str, Any]] = None
    created_at: datetime

    class Config:
        from_attributes = True


class AIAssistantMessageListResponse(BaseModel):
    total: int
    items: List[AIAssistantMessageResponse]


# ========== 对话相关 ==========

class AIAssistantChatRequest(BaseModel):
    project_id: str
    session_id: Optional[str] = None
    user_message: str = Field(..., min_length=1, max_length=8000)
    # 可选：限制检索范围，加速问答
    scope_filter: Optional[List[str]] = Field(
        None,
        description="检索范围过滤，如 ['project', 'chapter', 'character']"
    )


class AIAssistantChatResponse(BaseModel):
    session_id: str
    user_message_id: str
    assistant_message_id: str
    answer: str
    citations: List[CitationItem] = Field(default_factory=list)
    proposal: Optional[EditProposal] = None
    used_config: Dict[str, Any] = Field(default_factory=dict)


# ========== 修改执行与回滚 ==========

class AIAssistantApplyRequest(BaseModel):
    message_id: str = Field(..., description="包含修改提案的 assistant 消息ID")
    confirm: bool = Field(False, description="必须显式确认才执行")


class AIAssistantApplyResultItem(BaseModel):
    scope: str
    action: str
    ref_id: Optional[str]
    ref_title: str
    success: bool
    log_id: Optional[str] = None
    error: Optional[str] = None


class AIAssistantApplyResponse(BaseModel):
    success: bool
    results: List[AIAssistantApplyResultItem] = Field(default_factory=list)
    message: str


class AIAssistantRollbackRequest(BaseModel):
    log_id: str


class AIAssistantRollbackResponse(BaseModel):
    success: bool
    message: str
    restored_to: Optional[str] = None


# ========== 修改日志相关 ==========

class AIAssistantEditLogItem(BaseModel):
    id: str
    project_id: str
    session_id: Optional[str]
    scope: str
    target_id: str
    target_title: Optional[str]
    action: str
    description: Optional[str]
    is_rolled_back: bool
    rolled_back_at: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class AIAssistantEditLogListResponse(BaseModel):
    total: int
    items: List[AIAssistantEditLogItem]


# ========== 配置校验 ==========

class AIAssistantConfigCheckResponse(BaseModel):
    available: bool
    provider: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    error: Optional[str] = None
    suggestions: List[str] = Field(default_factory=list)
