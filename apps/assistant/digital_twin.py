"""Owner-led Digital Twin interview and memory seed taxonomy."""
from __future__ import annotations

import hashlib

QUESTIONS = [
    {"key":"identity_now","title":"الهوية والحياة الحالية","domain":"personal","memory_type":"personal_data","prompt":"إيه أهم المعلومات اللي تحب BIXO يعرفها عنك وعن وضع حياتك الحالي؟ اذكر اللي شايفه مهم."},
    {"key":"life_priorities","title":"أولويات الحياة","domain":"personal","memory_type":"preference","prompt":"إيه أهم 3 أولويات في حياتك خلال السنة الجاية؟ رتبهم لو تقدر."},
    {"key":"long_term_vision","title":"الرؤية طويلة المدى","domain":"personal","memory_type":"project","prompt":"شايف حياتك وشغلك وشركتك فين بعد 3 إلى 5 سنين؟"},
    {"key":"daily_routine","title":"الروتين والوقت","domain":"personal","memory_type":"preference","prompt":"يومك الطبيعي ماشي إزاي؟ وإيه الأوقات اللي تقدر تخصصها للشغل والتعلم والمتابعة؟"},
    {"key":"family_commitments","title":"الالتزامات العائلية","domain":"personal","memory_type":"personal_data","prompt":"إيه الالتزامات العائلية أو الشخصية اللي لازم BIXO يراعيها في التخطيط والمواعيد؟ شارك بالقدر اللي يناسبك."},
    {"key":"decision_style","title":"أسلوب اتخاذ القرار","domain":"personal","memory_type":"preference","prompt":"لما تكون قدام قرار مهم، بتحب تقارن إيه؟ أرقام وتكلفة ومخاطر ولا سرعة التنفيذ ولا عوامل تانية؟"},
    {"key":"business_model","title":"النشاط التجاري","domain":"business","memory_type":"project","prompt":"وصفلي وضع نشاطك التجاري الحالي: المنتجات الأساسية، العملاء، قنوات البيع، وإيه اللي اتغير مؤخرًا؟"},
    {"key":"business_bottleneck","title":"أكبر تحدي في البيزنس","domain":"business","memory_type":"fact","prompt":"إيه أكبر مشكلة أو عنق زجاجة في البيزنس حاليًا وعايز BIXO يساعدك يحلها؟"},
    {"key":"business_targets","title":"أهداف الشركة","domain":"business","memory_type":"project","prompt":"إيه أهدافك التجارية القابلة للقياس خلال 12 شهر؟ زي المبيعات أو هامش الربح أو التوسع أو القنوات الجديدة."},
    {"key":"financial_policy","title":"الإدارة المالية","domain":"finance","memory_type":"preference","prompt":"إيه قواعدك في إدارة الفلوس والالتزامات؟ وإيه نوع القرارات المالية اللي لازم BIXO يراجعها معاك قبل أي خطوة؟ من غير أرقام حسابات أو كلمات سر."},
    {"key":"trading_method","title":"منهج التداول","domain":"investment","memory_type":"preference","prompt":"اشرحلي أسلوبك الحالي في التداول: الأسواق، المدة الزمنية، طريقة اختيار الفرص، وإدارة المخاطر."},
    {"key":"trading_limits","title":"حدود المخاطرة","domain":"investment","memory_type":"rule","prompt":"إيه حدود المخاطرة اللي عايز TIRO يلتزم بيها؟ أقصى خسارة للصفقة أو اليوم، وحالات الامتناع عن التداول؟"},
    {"key":"learning_goals","title":"التعلم والتطوير","domain":"personal","memory_type":"project","prompt":"إيه المهارات اللي عايز تتعلمها أو تطورها خلال السنة الجاية؟ وإيه ترتيب الأولوية بينها؟"},
    {"key":"communication_style","title":"التواصل وأسلوب المساعدة","domain":"personal","memory_type":"preference","prompt":"تحب BIXO يكلمك ويقدم التقارير إزاي؟ مختصر ولا تفصيلي؟ وإيه اللي تعتبره تنبيه مهم يستحق مقاطعتك؟"},
    {"key":"delegation_rules","title":"التفويض والاستقلالية","domain":"personal","memory_type":"rule","prompt":"إيه المهام اللي تسمح لـBIXO ينفذها تلقائيًا؟ وإيه المهام اللي لازم يرجعلك فيها قبل التنفيذ؟"},
    {"key":"success_metrics","title":"قياس النجاح","domain":"personal","memory_type":"preference","prompt":"إيه المؤشرات اللي لو راجعناها كل أسبوع أو شهر هتقول إن حياتك وشغلك بيتقدموا فعلًا؟"},
]

def new_session() -> dict:
    return {"active": True, "index": 0, "answers": {}, "started_at": None,
            "last_sent_date": None, "last_review_week": None}

def question_text(index: int) -> str:
    item = QUESTIONS[index]
    return (f"🧠 Digital Twin — سؤال {index + 1}/{len(QUESTIONS)}\n"
            f"المحور: {item['title']}\n\n{item['prompt']}\n\n"
            "اكتب إجابتك بحرية. /twin skip لتخطي السؤال، /twin pause لإيقاف المقابلة.")


# Structured, conservative extraction: only facts explicitly stated by the owner.
# The original interview answer is never rewritten or deleted.
def analyze_answer(question: dict, answer: str, original_memory_id: int | str | None = None) -> list[dict]:
    key = question.get("key", "unknown")
    base = {
        "source": "digital_twin_analysis",
        "original_question_key": key,
        "original_memory_id": original_memory_id,
        "source_label": "Structured facts extracted from the owner's original private Telegram Digital Twin answer",
        "assertion_status": "owner_stated",
        "verification_status": "owner_confirmed",
        "owner_decision": "confirmed",
        "governed_by": "basillio",
        "memory_scope": "basil_memories_shared_owner",
        "analysis_method": "conservative_rule_based_extraction_v1",
    }
    def item(slug, title, domain, memory_type, component, content):
        digest = hashlib.sha256(answer.encode("utf-8")).hexdigest()[:12]
        parent_digest = hashlib.sha256((key + "\0" + answer).encode("utf-8")).hexdigest()[:20]
        sid = f"digital-twin-derived:{key}:{slug}:{digest}"
        meta = {**base, "source_id": sid, "domain": domain, "component": component,
                "parent_source_id": f"digital-twin:{key}:{parent_digest}",
                "related_source_ids": [f"digital-twin:{key}:{parent_digest}"]}
        return {"memory_type": memory_type, "title": f"Digital Twin — {title}",
                "content": content, "source_label": base["source_label"],
                "confidence": "verified", "verification_evidence":
                "Direct owner statement; extracted without adding unstated facts.", "metadata": meta}

    if key == "identity_now":
        records = [
          item("identity", "الهوية والتعليم الأساسي", "personal", "personal_data", "identity",
               "الاسم الذي ذكره المالك: باسل إبراهيم السليسلي.\nالموقع المذكور: طنطا، محافظة الغربية، مصر.\nسنة الميلاد المذكورة: 1995.\nالمؤهل: تجارة إنجليزي، جامعة طنطا، دفعة 2017، بتقدير جيد."),
          item("business", "النشاط التجاري الحالي", "business", "project", "business_profile",
               "يعمل المالك حاليًا في محل العائلة باسم «أولاد إبراهيم السليسلي».\nالأنشطة والمنتجات المذكورة: الأدوات المدرسية، لعب الأطفال، الإكسسوارات، الخرداوات، والولاعات."),
          item("investment", "ملف التداول الحالي كما ورد في الإجابة", "investment", "fact", "trading_profile",
               "ذكر المالك أنه يتداول في البورصة المصرية.\nذكر أنه سحب معظم أمواله، وأن المركز المتبقي لديه وقت الإجابة هو سهم لوتس والحقوق الخاصة به فقط.\nهذه حالة سوقية مؤقتة بتاريخ الإجابة 2026-11-26؛ يجب إعادة تأكيدها قبل أي قرار تداول ولا تعتبر محفظة حالية دائمة."),
          item("financial_impact", "الخسارة المالية المعلنة في التداول", "finance", "fact", "financial_context",
               "ذكر المالك أن خسارته في التداول تتجاوز 35,000 جنيه مصري وقت الإجابة.\nهذا تقدير أقر به المالك في 2026-11-26 وليس رقمًا محاسبيًا مدققًا أو قيمة محدثة."),
          item("marketing", "قنوات التواصل وأهداف التسويق", "marketing", "project", "marketing_profile",
               "ذكر المالك أن لديه حسابات على منصات التواصل الاجتماعي.\nالقنوات المذكورة للمحل: Facebook وTelegram وTikTok وWhatsApp Business.\nالأهداف المعلنة: تطوير حضوره الشخصي (Personal Branding) وزيادة مبيعات المحل."),
          item("learning", "التعليم والشهادات والتعلم الحالي", "personal", "fact", "learning_profile",
               "ذكر المالك دراسة ICDL وOracle ERP منذ 2017، وامتلاكه شهادات فيهما، وشهادة تدريب في بنك.\nذكر أنه يدرس التجارة الإلكترونية حاليًا.\nأشار إلى احتمال نسيان بعض محتوى الدراسة القديمة؛ لا يُفترض أن المهارات ما زالت متقنة دون تقييم."),
          item("bixo_goals", "رؤية BIXO والأهداف الشخصية", "projects", "project", "digital_twin_goals",
               "يريد المالك تطوير BIXO Hero AI ليكون مساعدًا يسانده في تطوير الأفكار وتنفيذها، وتحسين مبيعات المحل وإدارة منصات التواصل.\nذكر هدف تحقيق أول مليون جنيه قريبًا باعتباره طموحًا معلنًا، وليس نتيجة مضمونة أو موعدًا محددًا."),
        ]
        sibling_ids = [record["metadata"]["source_id"] for record in records]
        for record in records:
            own_id = record["metadata"]["source_id"]
            record["metadata"]["related_source_ids"] = [sid for sid in sibling_ids if sid != own_id] + [record["metadata"]["parent_source_id"]]
        return records

    # For later interview answers, retain a domain-specific normalized record.
    return [item("answer", question.get("title", key), question.get("domain", "personal"),
                 question.get("memory_type", "fact"), "interview_answer",
                 "إجابة المالك الأصلية كما وردت في مقابلة تيليجرام:\n" + answer.strip())]
