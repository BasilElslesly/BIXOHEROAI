"""BASILLIO supervisor and owner-agent registry.

All owner agents share the same authenticated owner identity and Basil Memories.
Specialties and assigned_domains are routing defaults, not owner authority tiers.
Tool availability still depends on configured integrations and task-scoped
toolsets; external or irreversible side effects remain subject to central
approval. Cross-domain work is coordinated by BASILLIO and the relevant
specialists.

توزيع المسؤوليات المعتمد من المالك (2026-11-30) موجود في ``app.agent_roles``:
هذا السجل يسقط منه ولا يكرر التوزيع. FINO ليس وكيلًا مستقلًا؛ هو هوية النظام
المحاسبي التنفيذية تحت مسؤولية WAVICA ولا يستقبل تفويضًا مباشرًا.
"""
from dataclasses import asdict, dataclass
from typing import Literal

from app.agent_roles import ROLES, domain_owner_map

AgentStatus = Literal["active", "existing", "system"]
AgentKind = Literal["supervisor", "assistant", "specialist", "system"]


@dataclass(frozen=True)
class AgentDefinition:
    agent_id: str
    name: str
    kind: AgentKind
    status: AgentStatus
    purpose: str
    authority_profile: str
    memory_scope: str
    assigned_domains: tuple[str, ...] = ()
    may_receive_delegations: bool = False
    system_only: bool = False


OWNER_AUTHORITY = "owner_authenticated_shared_authority; common Basil Memories; side effects remain subject to central approval and connected-tool availability"
OWNER_MEMORY = "basil_memories_shared_owner"

_PURPOSE = {
    "basillio": "المنسق المركزي ومتحكم تنفيذ المهام: إدارة الأولويات والموافقات وتجميع النتائج وتنسيق كل مسارات العمل. لا ينفذ تغييرات الكود بنفسه.",
    "bixo": "المنفذ الفعلي الوحيد للبرمجة والأتمتة التقنية: بناء workflows وn8n وواجهات API وWebhooks وMCP والتكاملات الشاملة بين مكونات النظام، مع تشغيل الاختبارات وإرفاق الأدلة. لا يعتمد تغييره بنفسه.",
    "vira": "المدير الهندسي والأمني: هندسة النظام والبنية، تصميم الحلول، مراجعة الكود والاختبارات، الأمن السيبراني والمصادقة والصلاحيات، اكتشاف الثغرات والتكاملات. مراجعته مستقلة وقراءة فقط؛ التنفيذ لـBIXO.",
    "niro": "مدير النمو والتسويق وتشغيل قنوات العملاء: استراتيجيات النمو والتجارة الإلكترونية، حسابات التواصل والحملات، صندوق الرسائل والتعليقات والردود ومتابعة العملاء وأتمتة التسويق. يحدد المتطلبات ويستخدم الموصلات المتاحة؛ BIXO يبني الربط البرمجي. لا هندسة ولا مراجعة كود.",
    "wavica": "المستشار المالي والمحاسبي: السياسات المحاسبية والقواعد الحتمية، مراجعة القيود والأستاذ والميزان والتقارير، المعالجات الضريبية، مراجعة مخرجات FINO واكتشاف التعارضات.",
    "sira": "البحث الخارجي والتقني والتحقق من المصادر: دراسة الأدوات والمكتبات ومشروعات GitHub وواجهات API/MCP والتوثيق والتراخيص والتوافق والأمان. تبحث وتوثق وتسلم مواصفات إلى BIXO؛ لا تنفذ تغييرات ولا تمنح اعتمادًا أمنيًا.",
    "tiro": "التداول وتحليل الأسواق والاستراتيجيات المالية، مع بقاء التداول الحقيقي مشروطًا بموافقة صريحة وتجريبيًا أولًا.",
    "diva": "إنتاج الصور والفيديو والمحتوى الإبداعي وواجهة المستخدم الثانوية، بصلاحيات محدودة.",
    "fino": "نظام المحاسبة التنفيذي التابع لـWAVICA: الحسابات والقيود والأستاذ والميزان والتقارير والمخزون والضريبة. ليس وكيلًا مستقلًا ولا يُفوَّض مباشرة.",
}

AGENTS: dict[str, AgentDefinition] = {}
for _agent_id, _role in ROLES.items():
    AGENTS[_agent_id] = AgentDefinition(
        _agent_id,
        _role.title,
        "supervisor" if _agent_id == "basillio" else "assistant" if _agent_id in {"bixo", "diva"} else "system" if _role.system_only else "specialist",
        "system" if _role.system_only else "active",
        _PURPOSE[_agent_id],
        OWNER_AUTHORITY,
        OWNER_MEMORY,
        _role.domains,
        _role.delegable,
        _role.system_only,
    )

DOMAIN_AGENT = domain_owner_map()


def list_agents() -> list[dict]:
    return [
        {**asdict(agent), "assigned_domains": list(agent.assigned_domains),
         "may_receive_delegations": agent.may_receive_delegations}
        for agent in AGENTS.values()
    ]


def delegable_agents() -> list[AgentDefinition]:
    return [agent for agent in AGENTS.values() if agent.may_receive_delegations]


def resolve_agent_for_domain(domain: str) -> tuple[str, str]:
    """يرجع (الوكيل المسؤول، طبيعة الإسناد) لمجال معروف فقط.

    أي مجال غير معروف يُرفض صراحةً: التوجيه الافتراضي الصامت إلى BIXO كان
    يخفي مجالات بلا مالك ويمنح BIXO عملًا لم يُقرَّر له.
    """
    key = str(domain or "").strip().lower()
    agent_id = DOMAIN_AGENT.get(key)
    if agent_id is None:
        raise ValueError(f"unrouted_domain:{key or '<empty>'}")
    if agent_id == "basillio":
        return agent_id, "supervisor_execution"
    return agent_id, "assigned_specialist" if agent_id != "bixo" else "bixo_coding_specialist_or_default"
