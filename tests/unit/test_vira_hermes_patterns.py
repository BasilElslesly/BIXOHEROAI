import json

from app import vira_security


def test_vira_scanner_applies_hermes_python_and_javascript_patterns(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    project = workspace / "projects" / "sample"
    project.mkdir(parents=True)
    (project / "unsafe.py").write_text(
        "import os, pickle, dill, torch, yaml, xml.etree.ElementTree as ET, joblib\n"
        "os.system(user_input)\n"
        "pickle.loads(blob)\ndill.loads(blob)\n"
        "torch.load(path)\n"
        "yaml.unsafe_load(blob)\n"
        "ET.fromstring(xml_payload)\n"
        "joblib.load(model_path)\n",
        encoding="utf-8",
    )
    (project / "unsafe.ts").write_text(
        "element.innerHTML = input;\n"
        "child_process.exec(command);\n"
        "const factory = new Function(source);\n"
        "document.write(input);\n",
        encoding="utf-8",
    )
    (project / "safe.py").write_text(
        "import yaml\nvalue = yaml.safe_load(data)\n", encoding="utf-8"
    )
    monkeypatch.setattr(vira_security, "WORKSPACE", workspace.resolve())
    monkeypatch.setattr(vira_security, "MAX_FILES", 50)
    monkeypatch.setattr(vira_security, "MAX_FINDINGS", 150)

    report = json.loads(vira_security.vira_scan_project("projects/sample"))
    rules = {item["rule"] for item in report["findings"]}

    assert report["hermes_security_guidance"]["status"] == "adapted-into-vira"
    assert report["hermes_security_guidance"]["python_rules"] >= 8
    assert report["hermes_security_guidance"]["javascript_rules"] >= 5
    assert {
        "PY-OS-SYSTEM", "PY-XML-UNSAFE", "PY-TORCH-UNSAFE-LOAD",
        "PY-PICKLE-VARIANTS", "PY-YAML-UNSAFE-VARIANT", "PY-JOBLIB-PICKLE",
        "JS-CHILD-PROCESS-EXEC", "JS-DANGEROUS-HTML", "JS-NEW-FUNCTION",
        "JS-DOCUMENT-WRITE",
    } <= rules
    assert report["limits"] and "فحص static" in report["limits"][0]


def test_vira_allows_core_orchestrator_for_security_review(tmp_path, monkeypatch):
    root=tmp_path/"workspace"; target=root/"core"/"agent-orchestrator"; target.mkdir(parents=True)
    monkeypatch.setattr(vira_security,"WORKSPACE",root.resolve())
    assert vira_security._project_root("core/agent-orchestrator") == target.resolve()
