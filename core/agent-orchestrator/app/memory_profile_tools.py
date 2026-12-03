"""أدوات ملف المستخدم وتجميع الذاكرة وحل التعارضات.

تقرأ هذه الأدوات ذاكرة Basil Memories وتشتق منها ملف المستخدم.
التجميع وحل التعارضات يعملان بوضع المعاينة أولًا.
التطبيق يحتاج إذنًا صريحًا من BASILLIO.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from app.config import get_settings

# The shared layer lives at the repository root.
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from shared import memory_profile as mp

logger = logging.getLogger(__name__)


def _database_url() -> str | None:
    return get_settings().database_url


async def get_bixo_user_profile(refresh: bool = False, user_id: str = "basil") -> dict:
    """أعِد ملف المستخدم: تفضيلاته وأسلوبه وحقائقه ومشاريعه وموضوعاته.

    refresh=True يعيد البناء من الذاكرة الحالية ويحفظه.
    بدونها يقرأ الملف المحفوظ إن وُجد، وإلا يبنيه مرة واحدة.
    """
    url = _database_url()
    if not url:
        return {"error": "قاعدة الذاكرة غير مهيأة."}
    if refresh:
        profile = await mp.refresh_user_profile(url, user_id)
    else:
        profile = await mp.load_user_profile(url, user_id)
        if profile is None:
            profile = await mp.refresh_user_profile(url, user_id)
    profile["note"] = (
        "الملف مشتق من Basil Memories عبر تجميع الذاكرة وتصعيد التعارضات."
        "هو ملخص موجّه لا بديل عن التفاصيل المحفوظة."
    )
    return profile


async def consolidate_bixo_memories(
    min_group: int = 3, apply: bool = False, user_id: str = "basil"
) -> dict:
    """اجمع ذاكرة المالك المتقاربة مواضيعها في ملخصات أعلى مستوى.

    apply=False هو الافتراضي: يعرض ما سيُكتب فقط.
    """
    url = _database_url()
    if not url:
        return {"error": "قاعدة الذاكرة غير مهيأة."}
    min_group = max(2, min(int(min_group), 20))
    dry_run = not apply
    result = await mp.consolidate_memories(url, user_id, min_group=min_group, dry_run=dry_run)
    if dry_run:
        result["note"] = "وضع المعاينة: لم يُكتب شيء. استخدم apply=true للتطبيق."
    return result


async def resolve_bixo_memory_conflicts(apply: bool = False, user_id: str = "basil") -> dict:
    """اكشف التعارضات بين ذاكرة المالك لنفس الموضوع وحسمها.

    apply=False هو الافتراضي: يعرض فقط.
    عند التطبيق: الذاكرة الأضعف تُعلَّم superseded ولا تُحذف.
    والتعارض الذي يخالف تأكيد المالك يبقى بانتظار قراره.
    """
    url = _database_url()
    if not url:
        return {"error": "قاعدة الذاكرة غير مهيأة."}
    dry_run = not apply
    result = await mp.resolve_contradictions(url, user_id, dry_run=dry_run)
    if dry_run:
        result["note"] = "وضع المعاينة: لم يُكتب شيء. استخدم apply=true للتطبيق."
    return result


def register_memory_profile_tools(agent) -> None:
    """يسجّل أدوات ملف المستخدم على وكيل."""
    agent.tool_plain(
        name="get_bixo_user_profile",
        description=(
            "اقرأ ملف المستخدم المشتق من Basil Memories: التفضيلات وأسلوب الكتابة "
            "والحقائق والقواعد والمشاريع والموضوعات المتكررة."
        ),
        timeout=30,
        retries=0,
    )(get_bixo_user_profile)
    agent.tool_plain(
        name="consolidate_bixo_memories",
        description=(
            "اعرض تجميع ذاكرة المالك المتقاربة مواضيعها في ملخصات أعلى مستوى. "
            "القيمة الافتراضية معاينة فقط."
        ),
        timeout=60,
        retries=0,
    )(consolidate_bixo_memories)
    agent.tool_plain(
        name="resolve_bixo_memory_conflicts",
        description=(
            "اعرض التعارضات بين ذاكرة المالك لنفس الموضوع وطريقة حسمها. "
            "القيمة الافتراضية معاينة فقط."
        ),
        timeout=60,
        retries=0,
    )(resolve_bixo_memory_conflicts)
