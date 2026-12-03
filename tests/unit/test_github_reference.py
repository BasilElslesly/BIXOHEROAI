import pytest

from app.github_reference import _repo_parts


def test_repo_parts_accepts_owner_repository():
    assert _repo_parts("pydantic/pydantic-ai") == ("pydantic", "pydantic-ai")


@pytest.mark.parametrize("value", ["", "repo", "../owner/repo", "owner/../repo", "https://github.com/a/b"])
def test_repo_parts_rejects_invalid_repository(value):
    with pytest.raises(ValueError):
        _repo_parts(value)


def test_owned_repo_rejects_other_owner():
    from app.github_reference import _owned_repo
    with pytest.raises(ValueError):
        _owned_repo("someone-else/repo")


def test_owned_repo_accepts_owner_repo():
    from app.github_reference import _owned_repo
    assert _owned_repo("BasilElslesly/pos") == ("BasilElslesly", "pos")


def test_safe_file_path_rejects_traversal_and_git_metadata():
    from app.github_reference import _safe_file_path
    for value in ("../secret", ".git/config", "a/../../b"):
        with pytest.raises(ValueError):
            _safe_file_path(value)


def test_authenticated_headers_require_token(monkeypatch):
    from app.github_reference import _authenticated_headers
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(RuntimeError):
        _authenticated_headers()


def test_management_tools_registered():
    from app.github_reference import register_github_management_tools
    class FakeAgent:
        def __init__(self): self.tools = {}
        def tool_plain(self, *, name, description, timeout, retries=0):
            def register(fn): self.tools[name] = fn; return fn
            return register
    agent = FakeAgent()
    register_github_management_tools(agent)
    assert {"github_repository_access", "github_create_branch", "github_commit_files",
            "github_create_issue", "github_create_pull_request", "github_merge_pull_request"} <= set(agent.tools)
