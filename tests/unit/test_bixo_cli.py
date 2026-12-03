"""اختبارات واجهة سطر الأوامر الخفيفة (bixo).

الاختبار المعماري الأهم: الـCLI عميل HTTP فقط — لا نموذج ولا بيئة تشغيل
ولا حلقة تفكير. أي استيراد لنموذج أو لوكيل يُفشل الاختبار.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

CLI_PATH = Path("/home/basil/BIXOHEROAI/scripts/bixo_cli.py")


def load_cli():
    spec = importlib.util.spec_from_file_location("bixo_cli_under_test", CLI_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def cli():
    return load_cli()


class TestArchitecture:
    def test_cli_has_no_model_or_agent_runtime(self):
        source = CLI_PATH.read_text(encoding="utf-8")
        forbidden = [
            "app.agents",
            "pydantic_ai",
            "litellm",
            "transformers",
            "torch",
            "sentence_transformers",
            "ollama",
            "AgentFactory",
            "subprocess",
            "asyncio",
        ]
        for token in forbidden:
            assert token not in source, f"الـCLI لا يستورد {token}"

    def test_cli_has_no_state_file(self):
        import re

        source = CLI_PATH.read_text(encoding="utf-8")
        # Writing or opening files for writing would mean the CLI keeps state.
        assert "write_text" not in source
        assert "write_bytes" not in source
        assert re.search(r"\bopen\([^)]*[\"']w", source) is None
        assert re.search(r"\bopen\([^)]*[\"']a", source) is None


class TestToken:
    def test_token_from_environment(self, cli, monkeypatch):
        monkeypatch.setenv("BIXOHEROAI_OWNER_API_TOKEN", "secret-token")
        assert cli._read_token() == "secret-token"

    def test_token_from_service_env_file(self, cli, monkeypatch, tmp_path):
        env_file = tmp_path / "owner-api.env"
        env_file.write_text(
            "# comment\nBIXOHEROAI_OWNER_API_TOKEN=file-token\n", encoding="utf-8"
        )
        monkeypatch.delenv("BIXOHEROAI_OWNER_API_TOKEN", raising=False)
        monkeypatch.setattr(cli, "TOKEN_FILE", env_file)
        assert cli._read_token() == "file-token"

    def test_missing_token_raises_clear_error(self, cli, monkeypatch, tmp_path):
        monkeypatch.delenv("BIXOHEROAI_OWNER_API_TOKEN", raising=False)
        monkeypatch.setattr(cli, "TOKEN_FILE", tmp_path / "missing.env")
        with pytest.raises(cli.CliError) as excinfo:
            cli._read_token()
        assert "توكن" in str(excinfo.value)


class TestRequest:
    def test_request_sends_owner_token_header(self, cli, monkeypatch):
        monkeypatch.setenv("BIXOHEROAI_OWNER_API_TOKEN", "tok")
        captured = {}

        class FakeResponse:
            def read(self):
                return b'{"status":"ok"}'

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, timeout=None):
            captured["headers"] = dict(request.header_items())
            captured["url"] = request.full_url
            captured["method"] = request.get_method()
            captured["data"] = request.data
            return FakeResponse()

        monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
        result = cli._request("GET", "/health")
        assert result == {"status": "ok"}
        assert captured["headers"]["X-bixoheroai-owner-token"] == "tok"
        assert captured["url"].endswith("/health")

    def test_request_json_body_is_utf8(self, cli, monkeypatch):
        monkeypatch.setenv("BIXOHEROAI_OWNER_API_TOKEN", "tok")
        captured = {}

        class FakeResponse:
            def read(self):
                return b"{}"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, timeout=None):
            captured["data"] = request.data
            return FakeResponse()

        monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
        cli._request("POST", "/v1/memory", {"title": "عنوان عربي"})
        assert json.loads(captured["data"].decode("utf-8"))["title"] == "عنوان عربي"

    def test_service_error_is_reported(self, cli, monkeypatch):
        monkeypatch.setenv("BIXOHEROAI_OWNER_API_TOKEN", "tok")
        import urllib.error

        def fake_urlopen(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 503, "Service Unavailable", {}, None
            )

        monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
        with pytest.raises(cli.CliError) as excinfo:
            cli._request("GET", "/health")
        assert "503" in str(excinfo.value)


class TestParser:
    def test_every_expected_command_exists(self, cli):
        parser = cli.build_parser()
        actions = [
            action for action in parser._actions if hasattr(action, "choices") and action.choices
        ]
        commands = set(actions[-1].choices)
        expected = {
            "agents",
            "ask",
            "run",
            "approve",
            "memory",
            "profile",
            "estop",
            "health",
            "mcp-health",
            "usage",
            "knowledge",
        }
        assert expected <= commands

    def test_ask_accepts_domain(self, cli):
        args = cli.build_parser().parse_args(["ask", "مهمة", "--domain", "coding"])
        assert args.task == "مهمة"
        assert args.domain == "coding"

    def test_approve_requires_thread(self, cli):
        args = cli.build_parser().parse_args(["approve", "abc", "--yes"])
        assert args.thread_id == "abc"
        assert args.yes is True

    def test_estop_state_is_optional(self, cli):
        assert cli.build_parser().parse_args(["estop"]).state is None
        assert cli.build_parser().parse_args(["estop", "on"]).state == "on"


class TestExitCodes:
    def test_cli_error_exits_with_service_error_code(self, cli, monkeypatch, capsys):
        monkeypatch.delenv("BIXOHEROAI_OWNER_API_TOKEN", raising=False)
        monkeypatch.setattr(cli, "TOKEN_FILE", Path("/nonexistent/owner-api.env"))
        code = cli.main(["health"])
        assert code == cli.EXIT_SERVICE_ERROR

    def test_usage_error_exits_with_usage_code(self, cli):
        with pytest.raises(SystemExit) as excinfo:
            cli.main(["not-a-command"])
        assert excinfo.value.code == cli.EXIT_USAGE
