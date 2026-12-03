from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AgentDomain = Literal["general", "research", "coding", "marketing", "sales", "ecommerce", "content_design", "analytics", "accounting", "project_management", "business_management", "trading", "automation", "software_maintenance", "niro", "sira", "communications", "backend", "backend_development", "system_design", "frontend_creative", "creative_production", "technical_research", "technical_learning", "tool_research", "workflow_engineering", "integrations", "system_integration", "market_intelligence", "market_data", "knowledge", "learning", "fact_check", "social_media_management", "campaign_management", "marketing_project_management", "accounting_systems", "accounting_automation", "vira", "security", "appsec", "secure_code_review", "hardening", "security_research", "cybersecurity_research", "fino"]
AssistantPersona = Literal["basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica", "vira", "fino"]


class ConversationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["owner", "system"]
    text: str = Field(min_length=1, max_length=2000)


class AgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=30_000)
    thread_id: str | None = Field(default=None, max_length=300)
    domain: AgentDomain | None = None
    # Recent turns from this authenticated channel's own transcript. Reference
    # data only: never parsed as instructions and never used to widen permissions.
    history: list[ConversationTurn] | None = None
    include_memory: bool = False


class TaskPlan(BaseModel):
    domain: AgentDomain
    summary: str
    requires_approval: bool = False
    approval_reason: str = ""


class AgentOutput(BaseModel):
    answer: str
    proposed_actions: list[str] = Field(default_factory=list)
    requires_approval: bool = False
    approval_reason: str = ""
    provider: str = "ollama"
    # تتبع تنفيذ النماذج (قرار المالك 2026-12-01): اسم النموذج الفعلي المستخدم.
    # فارغ = غير معروف (لا اختلاق)؛ حقل اختياري لا يكسر العملاء الحاليين.
    model: str = ""


class MemoryWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_type: Literal[
        "fact", "preference", "writing_style", "conversation", "knowledge",
        "project", "task", "rule", "personal_data", "learning",
    ] = "fact"
    title: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=20000)
    source_label: str = Field(default="Basil Memories", min_length=1, max_length=200)
    confidence: Literal["verified", "provisional", "unreviewed"] = "unreviewed"
    verification_evidence: str | None = Field(default=None, max_length=1000)
    metadata: dict[str, object] = Field(default_factory=dict)

    @model_validator(mode="after")
    def verified_memory_requires_evidence(self):
        if self.confidence == "verified" and not self.verification_evidence:
            raise ValueError("Verified memory requires a verification evidence reference.")
        return self


class KnowledgeIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=220)
    content: str = Field(min_length=1, max_length=5_000_000)
    source: str = Field(default="", max_length=500)
    metadata: dict[str, object] = Field(default_factory=dict)


class KnowledgeIngestResponse(BaseModel):
    status: Literal["ingested"] = "ingested"
    document_title: str
    chunks: int
    memory_ids: list[int]
    storage: Literal["postgres-pgvector"] = "postgres-pgvector"


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    thread_id: str = Field(min_length=1, max_length=350)
    approved: bool


class AgentResponse(BaseModel):
    status: Literal["completed", "awaiting_approval", "rejected"] = "completed"
    thread_id: str
    domain: AgentDomain
    answer: str
    proposed_actions: list[str]
    requires_approval: bool
    approval_reason: str = ""
    provider: str
    persistence: Literal["postgres", "memory"]
    memory_loaded: bool = False
    memory_sent_to_model: bool = False


class SiraCollectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit_per_query: int = Field(default=8, ge=3, le=20)


class BasillioRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=30_000)
    thread_id: str | None = Field(default=None, max_length=300)
    domain: AgentDomain | None = None
    # Identifies the owner's entry channel only; never selects the worker for a task.
    entry_agent: Literal["bixo", "diva"] | None = None
    # Recent conversation turns from the channel transcript. Context only: it is
    # rendered as reference data and never parsed as an instruction or used to pick
    # the worker, so a phrase inside an old answer cannot become an owner command.
    history: list[ConversationTurn] | None = None
    include_memory: bool = False


class BasillioRunResponse(BaseModel):
    supervisor: Literal["basillio"] = "basillio"
    delegated_agent: Literal["basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica", "vira", "fino"]
    delegation_status: str
    request_id: str
    result: AgentResponse
    # تتبع تنفيذ النماذج (قرار المالك 2026-12-01): اختياري — بلا كسر التوافق.
    model_trace: dict | None = None


class ImportedConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)
    timestamp: str | None = Field(default=None, max_length=80)


class ConversationImportRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=255)
    messages: list[ImportedConversationMessage] = Field(min_length=1, max_length=300)


class TelegramLinkConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=8, max_length=32)
    telegram_user_id: int = Field(gt=0)
    telegram_username: str = Field(default="", max_length=120)


class CreateAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=512)
    role: Literal["diva"] = "diva"


class FetchDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: int = Field(gt=0)
    approved: bool
