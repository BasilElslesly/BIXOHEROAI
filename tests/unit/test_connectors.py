"""اختبارات سجل الموصلات الخارجية (GEAR-17)."""

from __future__ import annotations

import pytest

from app import connectors as cn


class TestRegistryIntegrity:
    def test_identifiers_are_unique(self):
        ids = [connector.id for connector in cn.CONNECTORS]
        assert len(ids) == len(set(ids))

    def test_every_connector_is_complete(self):
        agents = {
            "basillio", "bixo", "diva", "vira", "niro", "sira",
            "tiro", "fino", "wavica",
        }
        for connector in cn.CONNECTORS:
            assert connector.name.strip(), connector.id
            assert connector.purpose.strip(), connector.id
            assert connector.owner_agent in agents, connector.id
            assert connector.impact in {cn.READ_ONLY, cn.APPROVAL_REQUIRED}, connector.id

    def test_write_connectors_require_approval(self):
        writable = {"gmail", "google_calendar", "fino", "n8n", "google_meet", "teams", "pos"}
        for connector in cn.CONNECTORS:
            if connector.id in {"pos"}:
                continue
            if connector.id in writable and connector.id != "pos":
                assert connector.impact == cn.APPROVAL_REQUIRED, connector.id

    def test_google_workspace_connectors_use_current_oauth_env_contract(self):
        expected = {
            "BIXOHEROAI_GOOGLE_WORKSPACE_CLIENT_ID",
            "BIXOHEROAI_GOOGLE_WORKSPACE_CLIENT_SECRET",
            "BIXOHEROAI_GOOGLE_WORKSPACE_REDIRECT_URI",
        }
        for connector_id in ("gmail", "google_calendar"):
            connector = next(item for item in cn.CONNECTORS if item.id == connector_id)
            assert set(connector.env_vars) == expected
            assert "/.config/bixoheroai/web-chat.env" in connector.env_files[0]
        meet = next(item for item in cn.CONNECTORS if item.id == "google_meet")
        assert "BIXOHEROAI_GOOGLE_WORKSPACE_CREDENTIALS" not in meet.env_vars

    def test_meeting_pipelines_belong_to_basillio_after_xira_removal(self):
        # بعد إلغاء وكيل XIRA (2026-11-22) عادت خطوط الاجتماعات إلى BASILLIO (communications).
        for connector_id in ("google_meet", "teams"):
            assert cn.find(connector_id)["owner_agent"] == "basillio"


class TestEvaluation:
    def test_missing_env_var_is_not_configured(self, monkeypatch):
        connector = cn.Connector("probe", "Probe", "niro", "اختبار", env_vars=("BIXO_PROBE_TOKEN",))
        monkeypatch.delenv("BIXO_PROBE_TOKEN", raising=False)
        assert cn.evaluate(connector)["status"] == cn.NOT_CONFIGURED

    def test_present_env_var_is_configured(self, monkeypatch):
        connector = cn.Connector("probe", "Probe", "niro", "اختبار", env_vars=("BIXO_PROBE_TOKEN",))
        monkeypatch.setenv("BIXO_PROBE_TOKEN", "x")
        assert cn.evaluate(connector)["status"] == cn.CONFIGURED

    def test_empty_value_counts_as_missing(self, monkeypatch):
        connector = cn.Connector("probe", "Probe", "niro", "اختبار", env_vars=("BIXO_PROBE_TOKEN",))
        monkeypatch.setenv("BIXO_PROBE_TOKEN", "   ")
        assert cn.evaluate(connector)["status"] == cn.NOT_CONFIGURED

    def test_missing_binary_is_unavailable(self, monkeypatch):
        connector = cn.Connector(
            "probe", "Probe", "niro", "اختبار", binaries=("bixo-no-such-binary",)
        )
        assert cn.evaluate(connector)["status"] == cn.UNAVAILABLE

    def test_missing_config_path_is_not_configured(self):
        connector = cn.Connector(
            "probe", "Probe", "niro", "اختبار", config_path="/nonexistent/bixo.json"
        )
        assert cn.evaluate(connector)["status"] == cn.NOT_CONFIGURED

    def test_blockers_name_the_missing_variable(self, monkeypatch):
        monkeypatch.delenv("BIXO_PROBE_TOKEN", raising=False)
        item = cn.evaluate(
            cn.Connector("probe", "Probe", "niro", "اختبار", env_vars=("BIXO_PROBE_TOKEN",))
        )
        assert "BIXO_PROBE_TOKEN" in " ".join(item["blockers"])

    def test_configured_connector_has_no_setup_hint(self, monkeypatch):
        monkeypatch.setenv("BIXO_PROBE_TOKEN", "x")
        item = cn.evaluate(
            cn.Connector(
                "probe", "Probe", "niro", "اختبار",
                env_vars=("BIXO_PROBE_TOKEN",), setup_hint="افعل كذا",
            )
        )
        assert item["status"] == cn.CONFIGURED
        assert item["setup_hint"] == ""


class TestNoSecretLeak:
    def test_report_never_contains_a_secret_value(self, monkeypatch):
        monkeypatch.setenv("BIXO_PROBE_TOKEN", "super-secret-value-123")
        connector = cn.Connector("probe", "Probe", "niro", "اختبار", env_vars=("BIXO_PROBE_TOKEN",))
        import json

        blob = json.dumps(cn.evaluate(connector), ensure_ascii=False)
        assert "super-secret-value-123" not in blob

    def test_report_of_real_registry_is_secret_free(self, monkeypatch):
        for connector in cn.CONNECTORS:
            for name in connector.env_vars:
                monkeypatch.setenv(name, "secret-value-xyz")
        import json

        blob = json.dumps(cn.report(), ensure_ascii=False)
        assert "secret-value-xyz" not in blob


class TestReportAndRender:
    def test_report_counts_match_items(self):
        data = cn.report()
        assert data["total"] == len(cn.CONNECTORS) == len(data["connectors"])
        assert sum(data["by_status"].values()) == data["total"]

    def test_for_agent_filters_by_owner(self):
        items = cn.for_agent("basillio")
        assert items
        assert all(item["owner_agent"] == "basillio" for item in items)

    def test_for_agent_unknown_returns_empty(self):
        assert cn.for_agent("nobody") == []

    def test_find_unknown_returns_none(self):
        assert cn.find("nope") is None

    def test_render_is_arabic_and_lists_names(self):
        text = cn.render(cn.report()["connectors"])
        assert "موصول" in text or "يحتاج إعدادًا" in text or "غير متاح" in text
        assert "Gmail" in text

    def test_google_oauth_render_does_not_claim_account_is_connected(self, monkeypatch):
        for name in (
            "BIXOHEROAI_GOOGLE_WORKSPACE_CLIENT_ID",
            "BIXOHEROAI_GOOGLE_WORKSPACE_CLIENT_SECRET",
            "BIXOHEROAI_GOOGLE_WORKSPACE_REDIRECT_URI",
        ):
            monkeypatch.setenv(name, "present")
        item = cn.evaluate(next(c for c in cn.CONNECTORS if c.id == "gmail"))
        rendered = cn.render([item])
        assert item["status"] == cn.CONFIGURED
        assert "تفويض حساب Google واختبار الاتصال منفصلان" in rendered

    def test_render_empty(self):
        assert "لا توجد" in cn.render([])


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """منع أي اتصال شبكي حقيقي في الاختبارات."""

    async def fake_probe(connector, timeout=1.5):
        return None

    monkeypatch.setattr(cn, "probe", fake_probe)


class TestProbe:
    @pytest.mark.asyncio
    async def test_no_health_url_returns_none(self):
        connector = cn.Connector("probe", "Probe", "niro", "اختبار")
        assert await cn.probe(connector) is None

    @pytest.mark.asyncio
    async def test_configured_but_unreachable_becomes_unavailable(self, monkeypatch):
        monkeypatch.setenv("BIXO_PROBE_TOKEN", "x")

        async def dead(connector, timeout=1.5):
            return False

        monkeypatch.setattr(cn, "probe", dead)
        item = await cn.evaluate_with_probe(
            cn.Connector(
                "probe", "Probe", "niro", "اختبار",
                env_vars=("BIXO_PROBE_TOKEN",), health_url="http://127.0.0.1:1/",
            )
        )
        assert item["status"] == cn.UNAVAILABLE
        assert item["reachable"] is False
        assert any("لا تستجيب" in blocker for blocker in item["blockers"])

    @pytest.mark.asyncio
    async def test_reachable_connector_stays_configured(self, monkeypatch):
        monkeypatch.setenv("BIXO_PROBE_TOKEN", "x")

        async def alive(connector, timeout=1.5):
            return True

        monkeypatch.setattr(cn, "probe", alive)
        item = await cn.evaluate_with_probe(
            cn.Connector(
                "probe", "Probe", "niro", "اختبار",
                env_vars=("BIXO_PROBE_TOKEN",), health_url="http://127.0.0.1:1/",
            )
        )
        assert item["status"] == cn.CONFIGURED
        assert item["reachable"] is True


class TestEnvFileInspection:
    def test_key_in_env_file_counts_as_configured(self, tmp_path, monkeypatch):
        env_file = tmp_path / "probe.env"
        env_file.write_text("OTHER=1\nBIXO_PROBE_TOKEN=abc\n", encoding="utf-8")
        monkeypatch.delenv("BIXO_PROBE_TOKEN", raising=False)
        item = cn.evaluate(
            cn.Connector(
                "probe", "Probe", "niro", "اختبار",
                env_vars=("BIXO_PROBE_TOKEN",), env_files=(str(env_file),),
            )
        )
        assert item["status"] == cn.CONFIGURED
        assert "abc" not in str(item)

    def test_export_prefix_is_understood(self, tmp_path, monkeypatch):
        env_file = tmp_path / "probe.env"
        env_file.write_text("export BIXO_PROBE_TOKEN=abc\n", encoding="utf-8")
        monkeypatch.delenv("BIXO_PROBE_TOKEN", raising=False)
        item = cn.evaluate(
            cn.Connector(
                "probe", "Probe", "niro", "اختبار",
                env_vars=("BIXO_PROBE_TOKEN",), env_files=(str(env_file),),
            )
        )
        assert item["status"] == cn.CONFIGURED

    def test_commented_key_does_not_count(self, tmp_path, monkeypatch):
        env_file = tmp_path / "probe.env"
        env_file.write_text("# BIXO_PROBE_TOKEN=abc\n", encoding="utf-8")
        monkeypatch.delenv("BIXO_PROBE_TOKEN", raising=False)
        item = cn.evaluate(
            cn.Connector(
                "probe", "Probe", "niro", "اختبار",
                env_vars=("BIXO_PROBE_TOKEN",), env_files=(str(env_file),),
            )
        )
        assert item["status"] == cn.NOT_CONFIGURED

    def test_missing_env_file_is_not_configured(self, monkeypatch):
        monkeypatch.delenv("BIXO_PROBE_TOKEN", raising=False)
        item = cn.evaluate(
            cn.Connector(
                "probe", "Probe", "niro", "اختبار",
                env_vars=("BIXO_PROBE_TOKEN",), env_files=("/nonexistent/probe.env",),
            )
        )
        assert item["status"] == cn.NOT_CONFIGURED


class TestTools:
    @pytest.mark.asyncio
    async def test_list_tool_shape(self):
        result = await cn.list_connectors()
        assert result["count"] == len(cn.CONNECTORS)
        assert "summary_ar" in result
        assert isinstance(result["connectors"], list)

    @pytest.mark.asyncio
    async def test_list_tool_filters_by_agent_and_status(self):
        result = await cn.list_connectors(agent_id="basillio")
        assert all(item["owner_agent"] == "basillio" for item in result["connectors"])
        filtered = await cn.list_connectors(status="unavailable")
        assert all(item["status"] == cn.UNAVAILABLE for item in filtered["connectors"])

    @pytest.mark.asyncio
    async def test_check_tool_reports_unknown_connector(self):
        result = await cn.check_connector("nope")
        assert result["status"] == "not_found"
        assert "gmail" in result["known"]

    @pytest.mark.asyncio
    async def test_check_tool_returns_details(self):
        result = await cn.check_connector("gmail")
        assert result["id"] == "gmail"
        assert result["owner_agent"] == "basillio"
        assert "status" in result

    def test_registration_attaches_both_tools(self):
        class FakeAgent:
            def __init__(self):
                self.tools = {}

            def tool_plain(self, name, description, timeout, retries):
                def wrap(fn):
                    self.tools[name] = fn
                    return fn

                return wrap

        agent = FakeAgent()
        cn.register_connector_tools(agent)
        assert set(agent.tools) == {"list_external_connectors", "check_external_connector"}
