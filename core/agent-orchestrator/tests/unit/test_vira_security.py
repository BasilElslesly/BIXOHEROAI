from __future__ import annotations
import json
import pytest
from app import vira_security

def test_vira_rejects_traversal_and_external_roots():
    with pytest.raises(ValueError): vira_security._project_root("../../etc")
    # SCAN_ROOTS now includes apps/, core/, projects/; everything else stays closed.
    with pytest.raises(ValueError): vira_security._project_root("docs")
    with pytest.raises(ValueError): vira_security._project_root("apps/../data")
    root = vira_security._project_root("core/agent-orchestrator")
    assert root.is_relative_to(vira_security.WORKSPACE)

def test_vira_http_check_rejects_non_loopback_without_network():
    with pytest.raises(ValueError): vira_security.vira_check_local_http_security("https://example.com")

def test_vira_scanner_never_returns_secret_values(monkeypatch, tmp_path):
    project=tmp_path/"apps"/"sample"; project.mkdir(parents=True)
    source=project/"settings.py"; secret="ghp_"+"A"*36
    source.write_text(f'TOKEN = "{secret}"\n',encoding="utf-8")
    monkeypatch.setattr(vira_security,"WORKSPACE",tmp_path)
    monkeypatch.setattr(vira_security,"importlib_available",lambda name:False)
    result=json.loads(vira_security.vira_scan_project("apps/sample"))
    assert result["findings_count"]==1
    assert "SECRET-GITHUB-TOKEN" in result["findings"][0]["rule"]
    assert secret not in json.dumps(result)

def test_vira_registers_full_security_toolkit():
    class FakeAgent:
        def __init__(self): self.names=[]
        def tool_plain(self,*,name,**kwargs):
            self.names.append(name)
            return lambda fn:fn
    agent=FakeAgent(); vira_security.register_vira_tools(agent)
    assert set(agent.names)=={"vira_scan_project","vira_audit_dependencies","vira_audit_containers","vira_check_local_http_security","submit_vira_security_finding","list_vira_security_findings"}
