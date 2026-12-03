"""سجل الموصلات الخارجية: ما هو موصول، وما يحتاج إعدادًا، وما لا يوجد بعد.

من Hermes (`manage_connections` + `config_backends`). الفكرة: BIXO لا يخترع
تكاملًا ولا يدّعي أنه موصول. لهذا يوجد سجل واحد يذكر لكل خدمة خارجية:

- **المعرّف والمالك**: أي وكيل مسؤول عنها.
- **حالة الإعداد**: `configured` (المتغيرات موجودة) أو `not_configured`
  (ناقصة) أو `unavailable` (البرنامج/الخادم غير موجود).
- **متغيرات البيئة المطلوبة بأسمائها فقط** — لا قيم، ولا أسرار.
- **ما المسموح منها**: قراءة فقط، أم كتابة تحتاج موافقة.

الغرض العملي: يسأل المالك "هل Gmail موصول؟" فيُجاب من الواقع لا من التخمين،
ويعرف ما الخطوة الواحدة المطلوبة لتفعيل أي خدمة.

لا يقرأ هذا الملف أي سر ولا يطبعه: يقارن أسماء المتغيرات فقط.
"""

from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass, field

logger = logging.getLogger("bixo.connectors")

#: حالات الإعداد.
CONFIGURED = "configured"
NOT_CONFIGURED = "not_configured"
UNAVAILABLE = "unavailable"

#: مستوى الأثر: قراءة فقط، أو كتابة تحتاج موافقة.
READ_ONLY = "read_only"
APPROVAL_REQUIRED = "approval_required"


@dataclass(frozen=True)
class Connector:
    """خدمة خارجية واحدة مع متطلباتها."""

    id: str
    name: str
    owner_agent: str
    purpose: str
    #: أسماء متغيرات البيئة المطلوبة (كلها) — القيم لا تُقرأ ولا تُطبع.
    env_vars: tuple[str, ...] = ()
    #: برامج يجب وجودها في PATH.
    binaries: tuple[str, ...] = ()
    #: مسار ملف إعداد يجب وجوده.
    config_path: str = ""
    #: ملفات بيئة تُفحص مفاتيحها (الأسماء فقط) لأن الخدمة تعمل بملف بيئة مستقل.
    env_files: tuple[str, ...] = ()
    impact: str = READ_ONLY
    #: ملاحظة الإعداد: الخطوة الواحدة المطلوبة للتفعيل.
    setup_hint: str = ""
    #: عنوان فحص الجاهزية؛ يُستعلم عنه فقط في مسار الأدوات (وليس في التقييم الخالص).
    health_url: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)


#: سجل الموصلات المعتمد. الإضافة = عنصر جديد هنا؛ لا كود جديد.
CONNECTORS: tuple[Connector, ...] = (
    Connector(
        "gmail",
        "Gmail",
        "basillio",
        "قراءة البريد وصياغة الردود؛ الإرسال يحتاج موافقة المالك.",
        env_vars=(
            "BIXOHEROAI_GOOGLE_WORKSPACE_CLIENT_ID",
            "BIXOHEROAI_GOOGLE_WORKSPACE_CLIENT_SECRET",
            "BIXOHEROAI_GOOGLE_WORKSPACE_REDIRECT_URI",
        ),
        env_files=(os.path.expanduser("~/.config/bixoheroai/web-chat.env"),),
        impact=APPROVAL_REQUIRED,
        setup_hint="بيانات OAuth غير مكتملة في web-chat.env؛ بعد تجهيزها يجب تفويض حساب المالك من صفحة Google.",
        tags=("communications", "email"),
    ),
    Connector(
        "google_calendar",
        "Google Calendar",
        "basillio",
        "قراءة المواعيد وكشف التعارضات؛ تعديل التقويم يحتاج موافقة.",
        env_vars=(
            "BIXOHEROAI_GOOGLE_WORKSPACE_CLIENT_ID",
            "BIXOHEROAI_GOOGLE_WORKSPACE_CLIENT_SECRET",
            "BIXOHEROAI_GOOGLE_WORKSPACE_REDIRECT_URI",
        ),
        env_files=(os.path.expanduser("~/.config/bixoheroai/web-chat.env"),),
        impact=APPROVAL_REQUIRED,
        setup_hint="بيانات OAuth موجودة؛ تفويض حساب المالك واختبار Calendar يظلان مطلوبين.",
        tags=("communications", "calendar"),
    ),
    Connector(
        "telegram_bixo",
        "تيليجرام BIXO",
        "basillio",
        "قناة تواصل المالك الأساسية مع BIXO.",
        env_vars=("TELEGRAM_BOT_TOKEN",),
        env_files=(os.path.expanduser("~/.config/bixoheroai/telegram.env"),),
        impact=READ_ONLY,
        setup_hint="توكن بوت BIXO في بيئة خدمة تيليجرام.",
        tags=("channel",),
    ),
    Connector(
        "telegram_diva",
        "تيليجرام DIVA",
        "diva",
        "قناة DIVA للمستخدمين الثانويين بحسابات معزولة.",
        env_vars=("DIVA_TELEGRAM_BOT_TOKEN", "DIVA_OWNER_TELEGRAM_ID"),
        env_files=(os.path.expanduser("~/.config/bixoheroai/diva-telegram.env"),),
        impact=READ_ONLY,
        setup_hint="توكن بوت DIVA ومعرّف المالك في بيئة خدمة DIVA.",
        tags=("channel",),
    ),
    Connector(
        "fino",
        "FINO للمحاسبة",
        "fino",
        "تطبيق المحاسبة الإنتاجي؛ القراءة والكتابة تمر عبر واجهته الموثقة.",
        env_vars=("FINO_API_BASE_URL", "FINO_MCP_USERNAME", "FINO_MCP_PASSWORD"),
        env_files=(
            os.path.expanduser("~/.config/bixoheroai/fino.env"),
            os.path.expanduser("~/.config/bixoheroai/fino-mcp.env"),
        ),
        impact=APPROVAL_REQUIRED,
        setup_hint="عنوان واجهة FINO وبيانات اعتماد MCP.",
        tags=("accounting",),
    ),
    Connector(
        "pos",
        "نقاط البيع",
        "wavica",
        "قراءة بيانات البيع والمخزون التشغيلي.",
        env_vars=("BIXOHEROAI_POS_API_BASE_URL", "BIXOHEROAI_POS_API_TOKEN"),
        health_url="http://127.0.0.1:8000/health",
        impact=READ_ONLY,
        setup_hint="تشغيل خادم نقاط البيع ثم ضبط عنوانه وتوكنه.",
        tags=("sales", "operations"),
    ),
    Connector(
        "n8n",
        "n8n للأتمتة",
        "niro",
        "تشغيل سير عمل الأتمتة ومراقبتها.",
        env_vars=("N8N_BASE_URL",),
        env_files=(os.path.expanduser("~/.config/bixoheroai/n8n.env"),),
        health_url="http://127.0.0.1:5678/healthz",
        impact=APPROVAL_REQUIRED,
        setup_hint="عنوان خادم n8n ومفتاح API في ملف بيئة n8n.",
        tags=("automation",),
    ),
    Connector(
        "github",
        "GitHub",
        "bixo",
        "إدارة مستودعات المالك: قراءة وكتابة وفروع وCommits وIssues وPull Requests عبر GitHub API.",
        env_vars=("GITHUB_TOKEN",),
        env_files=(os.path.expanduser("~/.config/bixoheroai/github.env"),),
        impact=APPROVAL_REQUIRED,
        setup_hint="يتطلب GITHUB_TOKEN صالحًا في github.env وصلاحيات مناسبة للمستودع.",
        tags=("coding", "reference"),
    ),
    Connector(
        "web_research",
        "البحث على الويب",
        "sira",
        "بحث وفتح صفحات عامة للقراءة فقط.",
        env_vars=(),
        impact=READ_ONLY,
        setup_hint="يستخدم خادم MCP المحلي للبحث؛ لا اعتماد إضافي.",
        tags=("research",),
    ),
    Connector(
        "desktop_commander",
        "تحكم سطح المكتب",
        "bixo",
        "إدارة ملفات سطح المكتب وعملياته تحت بوابة الموافقة.",
        env_vars=(),
        binaries=("node",),
        impact=APPROVAL_REQUIRED,
        setup_hint="خادم MCP محلي يحتاج Node.js.",
        tags=("desktop",),
    ),
    Connector(
        "google_meet",
        "Google Meet",
        "basillio",
        "خطوط الاجتماعات: حضور وإدارة جلسات.",
        env_vars=("BIXOHEROAI_GOOGLE_MEET_ENABLED",),
        impact=APPROVAL_REQUIRED,
        setup_hint="تكامل Google Meet المستقل غير منفذ بعد؛ اعتماد Gmail/Calendar لا يفعّله تلقائيًا.",
        tags=("meetings",),
    ),
    Connector(
        "teams",
        "Microsoft Teams",
        "basillio",
        "خطوط فرق العمل: قنوات واجتماعات.",
        env_vars=("BIXOHEROAI_TEAMS_CREDENTIALS",),
        impact=APPROVAL_REQUIRED,
        setup_hint="يحتاج تسجيل تطبيق Microsoft Entra واعتمادًا للمالك.",
        tags=("meetings", "chat"),
    ),
    Connector(
        "browser",
        "متصفح BIXO الدائم",
        "basillio",
        "تصفح ويب حقيقي بجلسة محفوظة، مع تحكم بشري من صفحة /browser.",
        binaries=("google-chrome",),
        impact=APPROVAL_REQUIRED,
        setup_hint="جاهز عبر Chromium/Chrome وجلسة المالك في ~/.local/share/bixoheroai/browser-profile.",
        tags=("browser", "web", "accounts"),
    ),
    Connector(
        "outlook",
        "Outlook / Microsoft 365",
        "basillio",
        "بريد وتقويم Microsoft بعد ربط الحساب.",
        env_vars=("BIXOHEROAI_MICROSOFT_GRAPH_CREDENTIALS",),
        impact=APPROVAL_REQUIRED,
        setup_hint="تسجيل تطبيق Microsoft Entra ثم حفظ اعتماد Graph.",
        tags=("communications", "email", "calendar"),
    ),
    Connector(
        "notion",
        "Notion",
        "basillio",
        "قراءة صفحات وقواعد Notion بعد ربط مساحة العمل.",
        env_vars=("BIXOHEROAI_NOTION_TOKEN",),
        impact=READ_ONLY,
        setup_hint="إنشاء تكامل Notion وحفظ التوكن.",
        tags=("knowledge", "workspace"),
    ),
    Connector(
        "linear",
        "Linear",
        "basillio",
        "متابعة مهام ومشاريع Linear.",
        env_vars=("BIXOHEROAI_LINEAR_API_KEY",),
        impact=APPROVAL_REQUIRED,
        setup_hint="مفتاح Linear API مع صلاحية القراءة أولًا.",
        tags=("tasks", "projects"),
    ),
    Connector(
        "slack",
        "Slack",
        "basillio",
        "قراءة قنوات Slack المصرح بها.",
        env_vars=("BIXOHEROAI_SLACK_BOT_TOKEN",),
        impact=APPROVAL_REQUIRED,
        setup_hint="تطبيق Slack Bot بصلاحيات قراءة محددة.",
        tags=("chat", "workspace"),
    ),
    Connector(
        "granola",
        "Granola",
        "basillio",
        "ملاحظات الاجتماعات عبر خادم MCP مصرح به.",
        env_vars=("BIXOHEROAI_GRANOLA_MCP_URL",),
        impact=READ_ONLY,
        setup_hint="رابط تفويض MCP من Granola.",
        tags=("meetings", "notes"),
    ),
    Connector(
        "whoop",
        "WHOOP",
        "basillio",
        "بيانات الصحة واللياقة بعد ربط الحساب.",
        env_vars=("BIXOHEROAI_WHOOP_CLIENT_ID", "BIXOHEROAI_WHOOP_CLIENT_SECRET"),
        impact=READ_ONLY,
        setup_hint="تطبيق WHOOP API واعتماد OAuth.",
        tags=("health",),
    ),
    Connector(
        "whatsapp_web",
        "WhatsApp Web",
        "basillio",
        "جلسة WhatsApp Web مربوطة يدويًا داخل متصفح المالك.",
        binaries=("google-chrome",),
        impact=APPROVAL_REQUIRED,
        setup_hint="افتح web.whatsapp.com من /browser وامسح رمز QR بنفسك.",
        tags=("channel", "accounts"),
    ),
    Connector(
        "stripe_link",
        "Stripe Link / Shop Pay",
        "wavica",
        "الدفع يحتاج بطاقة أحادية الاستخدام وموافقة لكل عملية؛ غير مفعّل.",
        env_vars=("BIXOHEROAI_STRIPE_LINK_ENABLED",),
        impact=APPROVAL_REQUIRED,
        setup_hint="يتطلب حساب Stripe Link وحدًا ائتمانيًا وموافقة مالية؛ غير متاح حاليًا.",
        tags=("payments", "blocked"),
    ),
)


def _env_present(name: str) -> bool:
    """هل المتغير معرَّف بقيمة غير فارغة؟ لا تُقرأ القيمة ولا تُطبع."""
    return bool(str(os.environ.get(name, "")).strip())


def _key_in_file(path: str, key: str) -> bool:
    """هل المفتاح موجود في ملف بيئة؟ تُقارن الأسماء فقط، والقيم تُهمَل فورًا."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                if stripped.split("=", 1)[0].strip().removeprefix("export ").strip() == key:
                    return True
    except OSError:
        return False
    return False


def _var_present(name: str, env_files: tuple[str, ...]) -> bool:
    """المتغير معرَّف في بيئة العملية أو في أحد ملفات البيئة المعروفة."""
    if _env_present(name):
        return True
    return any(_key_in_file(path, name) for path in env_files)


def evaluate(connector: Connector) -> dict:
    """يقيّم حالة موصل واحد من الواقع (أسماء متغيرات وبرامج فقط)."""
    missing_env = [
        name for name in connector.env_vars if not _var_present(name, connector.env_files)
    ]
    missing_bins = [name for name in connector.binaries if shutil.which(name) is None]
    missing_path = bool(connector.config_path) and not os.path.exists(connector.config_path)
    if missing_bins:
        status = UNAVAILABLE
    elif missing_env or missing_path:
        status = NOT_CONFIGURED
    else:
        status = CONFIGURED
    blockers: list[str] = []
    if missing_bins:
        blockers.append("برامج غير مثبتة: " + ", ".join(missing_bins))
    if missing_env:
        blockers.append("متغيرات بيئة ناقصة: " + ", ".join(missing_env))
    if missing_path:
        blockers.append("ملف إعداد مفقود: " + connector.config_path)
    return {
        "id": connector.id,
        "name": connector.name,
        "owner_agent": connector.owner_agent,
        "status": status,
        "impact": connector.impact,
        "purpose": connector.purpose,
        "blockers": blockers,
        "setup_hint": connector.setup_hint if status != CONFIGURED else "",
        "tags": list(connector.tags),
    }


async def probe(connector: Connector, timeout: float = 1.5) -> bool | None:
    """يفحص جاهزية الخدمة عبر عنوانها. يعيد None إذا لا يوجد عنوان للفحص.

    لا يُستدعى في التقييم الخالص (`evaluate`) حتى تبقى نتائج الاختبارات حتمية.
    """
    if not connector.health_url:
        return None
    try:
        import httpx

        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            response = await client.get(connector.health_url)
        return response.status_code < 500
    except Exception:  # noqa: BLE001 - أي فشل اتصال يعني غير متاح
        return False


async def evaluate_with_probe(connector: Connector) -> dict:
    """تقييم كامل يتضمن الجاهزية الفعلية للخدمة."""
    item = evaluate(connector)
    reachable = await probe(connector)
    item["reachable"] = reachable
    if reachable is False and item["status"] == CONFIGURED:
        item["status"] = UNAVAILABLE
        item["blockers"].append("الخدمة لا تستجيب على " + connector.health_url)
    return item


def report() -> dict:
    """حالة كل الموصلات: ملخص + التفاصيل، بلا أي سر."""
    items = [evaluate(connector) for connector in CONNECTORS]
    counts = {CONFIGURED: 0, NOT_CONFIGURED: 0, UNAVAILABLE: 0}
    for item in items:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {
        "total": len(items),
        "by_status": counts,
        "connectors": items,
        "note": (
            "الحالة مبنية على وجود أسماء المتغيرات والبرامج فقط؛ "
            "لا تُقرأ أي قيمة سرية ولا تُطبع."
        ),
    }


def for_agent(agent_id: str) -> list[dict]:
    """موصلات وكيل معيّن مع حالتها."""
    key = (agent_id or "").strip().lower()
    return [evaluate(connector) for connector in CONNECTORS if connector.owner_agent == key]


def find(connector_id: str) -> dict | None:
    """يبحث عن موصل بمعرّفه."""
    for connector in CONNECTORS:
        if connector.id == connector_id.strip():
            return evaluate(connector)
    return None


def render(items: list[dict] | None = None) -> str:
    """عرض عربي مختصر لحالة الموصلات."""
    data = items if items is not None else report()["connectors"]
    labels = {CONFIGURED: "موصول", NOT_CONFIGURED: "يحتاج إعدادًا", UNAVAILABLE: "غير متاح"}
    lines: list[str] = []
    for item in data:
        line = f"- {item['name']} [{item['owner_agent']}]: {labels.get(item['status'], item['status'])}"
        if item["id"] in {"gmail", "google_calendar"} and item["status"] == CONFIGURED:
            line += " — بيانات OAuth جاهزة؛ تفويض حساب Google واختبار الاتصال منفصلان"
        if item["blockers"]:
            line += " — " + "; ".join(item["blockers"])
        lines.append(line)
    return "\n".join(lines) if lines else "لا توجد موصلات مسجَّلة."


# ---------------------------------------------------------------- الأدوات


async def list_connectors(agent_id: str = "", status: str = "") -> dict:
    """اعرض الموصلات الخارجية وحالتها الحقيقية ومن يملكها."""
    items = [
        await evaluate_with_probe(connector)
        for connector in CONNECTORS
        if not agent_id.strip() or connector.owner_agent == agent_id.strip().lower()
    ]
    by_status = {CONFIGURED: 0, NOT_CONFIGURED: 0, UNAVAILABLE: 0}
    for item in items:
        by_status[item["status"]] = by_status.get(item["status"], 0) + 1
    if status.strip():
        items = [item for item in items if item["status"] == status.strip().lower()]
    return {
        "count": len(items),
        "by_status": by_status,
        "connectors": items,
        "summary_ar": render(items),
        "note": report()["note"],
    }


async def check_connector(connector_id: str) -> dict:
    """اعرض حالة موصل واحد وما ينقصه بالضبط."""
    item = find(connector_id)
    if item is None:
        return {
            "status": "not_found",
            "connector_id": connector_id,
            "known": [connector.id for connector in CONNECTORS],
        }
    return item


def register_connector_tools(agent) -> None:
    """يسجّل أدوات الموصلات (قراءة حالة فقط، لا تفعيل تلقائي)."""
    agent.tool_plain(
        name="list_external_connectors",
        description=(
            "اعرض الخدمات الخارجية المسجَّلة (Gmail، التقويم، تيليجرام، FINO، n8n، "
            "الاجتماعات…) وحالتها الحقيقية: موصولة أو تحتاج إعدادًا، ومن الوكيل المسؤول عنها. "
            "لا يقرأ أي سر؛ يقارن أسماء المتغيرات فقط."
        ),
        timeout=20,
        retries=0,
    )(list_connectors)
    agent.tool_plain(
        name="check_external_connector",
        description="اعرض حالة موصل واحد بالتفصيل وما ينقصه بالضبط ليعمل.",
        timeout=15,
        retries=0,
    )(check_connector)
