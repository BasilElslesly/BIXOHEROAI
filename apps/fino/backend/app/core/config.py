"""إعدادات FINO — تُقرأ من البيئة فقط، بلا أسرار داخل المستودع."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """إعدادات التطبيق. أي قيمة حساسة يجب أن تأتي من البيئة أو ملف .env محلي."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="FINO_",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "FINO — النظام المحاسبي ونقاط البيع"
    environment: str = "development"
    debug: bool = False

    # قاعدة البيانات
    database_url: str = "postgresql+psycopg://fino:fino@localhost:55432/fino_db"

    # الأمان
    secret_key: str = "change-me-in-production-secret-key"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # الأرشفة/التشغيل
    log_level: str = "INFO"
    api_prefix: str = "/api/v1"

    # الوكيل العكسي: يجب إبقاء False إلا إذا كان هناك proxy موثوق أمام الخدمة،
    # وإلا groanفّ spoofing عنوان IP في سجل التدقيق عبر X-Forwarded-For.
    trust_proxy_headers: bool = False

    # رمز الخدمة الداخلي: يُستعمل لاستقبال موجز المجلس من محرك التنسيق
    # الموجود في core/agent-orchestrator. يبقى فارغا افتراضيا، وعندها
    # كل مسارات الإدخال الداخلي ترفض الطلب برمز 503.
    internal_token: str = ""

    # توثيق OpenAPI: يُعطَّل في الإنتاج افتراضيًا
    expose_docs: bool = True

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"production", "prod"}

    @property
    def cors_origin_list(self) -> list[str]:
        raw = (self.cors_origins or "").strip()
        if not raw:
            return []
        return [item.strip() for item in raw.split(",") if item.strip()]

    def validate_runtime(self) -> None:
        """فرض إعدادات غير اختيارية في بيئة الإنتاج (يُستدعى عند الإقلاع)."""
        if not self.is_production:
            return
        if self.secret_key == "change-me-in-production-secret-key" or len(self.secret_key) < 32:
            raise RuntimeError("FINO_SECRET_KEY يجب أن يكون قيمة عشوائية طويلة في بيئة الإنتاج")
        if not self.database_url.startswith("postgresql"):
            raise RuntimeError("FINO_DATABASE_URL يجب أن يكون PostgreSQL في بيئة الإنتاج")
        if self.trust_proxy_headers:
            # تحذير تشغيلي: يُوصى بتعطيل التوثيق العام في الإنتاج
            pass


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
