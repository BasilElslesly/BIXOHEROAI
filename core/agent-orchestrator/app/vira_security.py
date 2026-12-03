"""VIRA bounded application-security toolkit: static, dependency and local HTTP checks.

All project scans are read-only. No exploit payloads, credential reads, destructive
requests, source execution, or production changes are permitted.
"""
from __future__ import annotations
import json, os, re, shutil, subprocess, sys
from urllib.request import HTTPRedirectHandler, build_opener
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

WORKSPACE = Path("/home/basil/BIXOHEROAI").resolve()
SCAN_ROOTS = {"apps", "projects", "core"}
BLOCKED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", "backups", "logs", "data", "models", ".bixo_home", ".tmp", "secrets", "credentials", "private"}
BLOCKED_NAMES = {".env", ".env.local", ".env.production", "credentials.json", "auth.json", "token.json", "cookies.txt", "cookies2.txt", "id_rsa", "id_ed25519"}
TEXT_SUFFIXES = {".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".html", ".sql", ".sh", ".md", ".txt", ".xml", ".properties", ".conf"}
MAX_FILES, MAX_FILE_BYTES, MAX_FINDINGS = 5000, 1_000_000, 150
SEVERITIES = {"critical", "high", "medium", "low", "info"}
SECRET_PATTERNS = (
 ("generic-secret", re.compile(r"""(?i)\b(?:api[_-]?key|client[_-]?secret|access[_-]?token|password|passwd)\b\s*[:=]\s*["'][^"'\s]{12,}["']""")),
 ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
 ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
 ("telegram-bot-token", re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{30,}\b")),
 ("private-key-header", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)
# Selected patterns adapted from vendor/hermes-agent/plugins/security-guidance/patterns.py.
# The upstream rule definitions derive from Anthropic claude-plugins-official under Apache-2.0;
# preserve its attribution/license notice when redistributing these adaptations.
PYTHON_HERMES_RULES = (
 ("PY-OS-SYSTEM", "high", re.compile(r"\bos\.system\s*\("), "os.system يشغّل shell وقد يفتح مسار command injection"),
 ("PY-XML-UNSAFE", "medium", re.compile(r"\b(?:xml\.etree\.ElementTree|ElementTree|ET)\.(?:parse|fromstring|XML)\s*\(|\bminidom\.(?:parse|parseString)\s*\(|\bxml\.sax\.(?:parse|make_parser)\b"), "تحليل XML غير موثوق قد يسبب XXE أو هجمات توسع الكيانات؛ راجع استخدام defusedxml"),
 ("PY-TORCH-UNSAFE-LOAD", "high", re.compile(r"\btorch\.load\s*\((?![^)\n]{0,200}weights_only\s*=\s*True)"), "torch.load بدون weights_only=True قد يفك pickle غير موثوق"),
 ("PY-PICKLE-VARIANTS", "high", re.compile(r"\b(?:cPickle|cloudpickle|dill)\.(?:load|loads)\s*\("), "تحميل pickle عبر مكتبة بديلة قد ينفذ كودًا"),
 ("PY-MARSHAL-LOAD", "high", re.compile(r"\bmarshal\.loads?\s*\("), "marshal ليس تنسيقًا آمنًا لبيانات غير موثوقة"),
 ("PY-SHELVE-LOAD", "high", re.compile(r"\bshelve\.open\s*\("), "shelve يعتمد على pickle؛ لا تفتح مخزنًا غير موثوق"),
 ("PY-JOBLIB-PICKLE", "high", re.compile(r"\bjoblib\.load\s*\(|\b(?:pd|pandas)\.read_pickle\s*\("), "joblib/pandas read_pickle يفكان pickle وقد ينفذان كودًا"),
 ("PY-NUMPY-PICKLE", "high", re.compile(r"\b(?:np|numpy)\.load\s*\([^)\n]{0,200}allow_pickle\s*=\s*True"), "numpy.load مع allow_pickle=True يسمح بتحميل كائنات pickle"),
 ("PY-YAML-UNSAFE-VARIANT", "high", re.compile(r"\b(?:yaml\.unsafe_load|yaml_unsafe_load)\s*\("), "yaml.unsafe_load يسمح ببناء كائنات Python من مدخلات غير موثوقة"),
)

JAVASCRIPT_HERMES_RULES = (
 ("JS-CHILD-PROCESS-EXEC", "high", re.compile(r"(?:child_process\.)?exec(?:Sync)?\s*\("), "child_process.exec يمرر command string إلى shell؛ استخدم execFile/spawn مع argv"),
 ("JS-NEW-FUNCTION", "high", re.compile(r"\bnew\s+Function\s*\("), "new Function يحول نصًا إلى كود قابل للتنفيذ"),
 ("JS-DANGEROUS-HTML", "high", re.compile(r"dangerouslySetInnerHTML|\.innerHTML\s*=|\.outerHTML\s*=|\.insertAdjacentHTML\s*\("), "مصدر HTML غير موثوق في DOM sink قد يسبب XSS؛ استخدم textContent أو sanitizer"),
 ("JS-DOCUMENT-WRITE", "medium", re.compile(r"\bdocument\.write\s*\("), "document.write قد يسبب XSS؛ استخدم DOM APIs آمنة"),
 ("JS-LEGACY-CIPHER", "medium", re.compile(r"\bcrypto\.create(?:Cipher|Decipher)\s*\("), "استخدم createCipheriv/createDecipheriv مع IV وخوارزمية حديثة"),
 ("JS-TLS-VERIFY-OFF", "high", re.compile(r"rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*['\"]?0"), "تعطيل TLS verification يفتح خطر MITM"),
)

STATIC_RULES = (
 ("PY-EVAL","high",re.compile(r"\beval\s*\("),"استخدام eval قد يسمح بتنفيذ مدخلات غير موثوقة"),
 ("PY-EXEC","high",re.compile(r"\bexec\s*\("),"استخدام exec يحتاج تبريرًا وحدودًا صارمة"),
 ("PY-SHELL","high",re.compile(r"\bshell\s*=\s*True"),"تشغيل أوامر عبر shell=True يزيد خطر command injection"),
 ("PY-PICKLE","high",re.compile(r"\bpickle\.(?:load|loads)\s*\("),"فك pickle من مصدر غير موثوق قد ينفذ كودًا"),
 ("PY-YAML-UNSAFE","medium",re.compile(r"\byaml\.load\s*\("),"yaml.load دون SafeLoader قد يسمح بإنشاء كائنات خطرة"),
 ("CORS-WILDCARD-CREDS","high",re.compile(r"allow_origins\s*=\s*\[[^\]]*['\"]\*['\"][^\]]*\][\s\S]{0,250}allow_credentials\s*=\s*True"),"CORS wildcard مع credentials غير آمن"),
 ("DEBUG-TRUE","medium",re.compile(r"\bdebug\s*=\s*True\b"),"وضع debug مفعّل صراحة"),
 ("TLS-VERIFY-OFF","high",re.compile(r"(?:verify\s*=\s*False|CERT_NONE)"),"تعطيل التحقق من TLS"),
 ("JWT-NONE","critical",re.compile(r"""(?i)algorithm\s*[:=]\s*["']none["']"""),"خوارزمية JWT none مرفوضة"),
 ("SQL-STRING-FORMAT","medium",re.compile(r"""(?i)(?:execute|executemany)\s*\(\s*(?:f["']|["'][^"']*%s?[^"']*["']\s*%)"""),"استعلام SQL قد يُبنى بدمج نصي بدل parameters"),
)

def _project_root(project_path: str) -> Path:
 raw=project_path.strip().replace("\\","/")
 candidate=Path(raw)
 if not raw or candidate.is_absolute() or any(x in {"",".",".."} for x in raw.split("/")): raise ValueError("استخدم مسارًا نسبيًا مثل apps/fino أو projects/pos-experiment.")
 if candidate.parts[0] not in SCAN_ROOTS: raise ValueError("VIRA تفحص التطبيقات والخدمات والمشروعات داخل apps/ أو core/ أو projects/ فقط.")
 root=(WORKSPACE/candidate).resolve(strict=True)
 if not root.is_relative_to(WORKSPACE) or not root.is_dir() or any(x.casefold() in BLOCKED_DIRS for x in root.relative_to(WORKSPACE).parts): raise ValueError("المسار غير صالح أو يحتوي مجلدًا محميًا.")
 return root

def _files(root: Path):
 count=0
 for current,dirs,names in os.walk(root,followlinks=False):
  dirs[:]=[x for x in dirs if x.casefold() not in BLOCKED_DIRS and not (Path(current)/x).is_symlink()]
  for name in names:
   p=Path(current)/name
   if p.is_symlink() or name.casefold() in BLOCKED_NAMES or name.casefold().startswith(".env"): continue
   if p.name!="Dockerfile" and p.suffix.casefold() not in TEXT_SUFFIXES: continue
   try:
    if p.stat().st_size>MAX_FILE_BYTES: continue
   except OSError: continue
   yield p
   count+=1
   if count>=MAX_FILES: return

def _finding(rule,severity,path,line,evidence,remediation):
 return {"rule":rule,"severity":severity,"file":path.relative_to(WORKSPACE).as_posix(),"line":line,"evidence":evidence[:220],"remediation":remediation[:500]}

def importlib_available(module):
 from importlib.util import find_spec
 try: return find_spec(module) is not None
 except (ImportError,ValueError): return False

def vira_scan_project(project_path: str) -> str:
 """Static AppSec/OWASP source scan; redacts secret values and never modifies files."""
 root=_project_root(project_path); findings=[]; scanned=0
 for path in _files(root):
  try: content=path.read_text(encoding="utf-8")
  except (OSError,UnicodeDecodeError): continue
  scanned+=1
  suffix=path.suffix.casefold()
  if suffix in {".py",".pyi",".js",".jsx",".ts",".tsx",".sql",".sh"}:
   for rule,severity,pattern,message in STATIC_RULES:
    for match in pattern.finditer(content):
     line_no=content.count("\n",0,match.start())+1
     source_line=content.splitlines()[line_no-1] if line_no <= len(content.splitlines()) else ""
     if path.name == "vira_security.py" and "re.compile(" in source_line and rule in {"PY-EXEC","PY-SHELL","TLS-VERIFY-OFF"}:
      continue
     if "# nosec VIRA-SQL-STRING-FORMAT" in source_line:
      continue
     findings.append(_finding(rule,severity,path,line_no,message,"راجع السياق، استخدم واجهات آمنة/parameters، وأضف اختبار منع regression."))
  if suffix in {".py", ".pyi"}:
   for rule,severity,pattern,message in PYTHON_HERMES_RULES:
    for match in pattern.finditer(content):
     line_no=content.count("\n",0,match.start())+1
     findings.append(_finding(rule,severity,path,line_no,message,"راجع مصدر البيانات؛ استخدم JSON أو safe_load أو weights_only=True أو واجهة آمنة مناسبة، ثم أضف اختبار regression."))
  elif suffix in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}:
   for rule,severity,pattern,message in JAVASCRIPT_HERMES_RULES:
    for match in pattern.finditer(content):
     line_no=content.count("\n",0,match.start())+1
     findings.append(_finding(rule,severity,path,line_no,message,"تحقق من مصدر المدخلات، تجنب shell/HTML sinks غير الآمنة، واستخدم APIs آمنة واختبار regression."))
  for n,line in enumerate(content.splitlines(),1):
   for rule,pattern in SECRET_PATTERNS:
    if pattern.search(line): findings.append(_finding("SECRET-"+rule.upper(),"critical",path,n,"احتمال وجود قيمة سرية مكشوفة؛ تم حجب القيمة بالكامل.","انقل السر إلى مخزن أسرار خارج المستودع، دوّر الاعتماد المتأثر، وافحص Git دون طباعة السر."))
  if len(findings)>=MAX_FINDINGS: break
 bandit={"status":"not-installed"}
 if importlib_available("bandit"):
  try:
   bandit_root = root / "app" if (root / "app").is_dir() else root
   p=subprocess.run([sys.executable,"-m","bandit","-r",str(bandit_root),"-f","json","-q","-x",",".join(sorted(BLOCKED_DIRS | {"tests","docs","website"}))],capture_output=True,text=True,timeout=120,check=False)
   data=json.loads(p.stdout or "{}"); results=data.get("results") or []
   bandit={"status":"completed" if p.returncode in (0,1) else "error","issues":len(results),"high":sum(x.get("issue_severity")=="HIGH" for x in results),"medium":sum(x.get("issue_severity")=="MEDIUM" for x in results),"low":sum(x.get("issue_severity")=="LOW" for x in results)}
   for item in results:
    if item.get("issue_severity") not in {"HIGH","MEDIUM"}: continue
    filename=Path(item.get("filename","")).resolve()
    if filename.is_relative_to(WORKSPACE): findings.append(_finding("BANDIT-"+str(item.get("test_id","UNKNOWN")),str(item.get("issue_severity","LOW")).casefold(),filename,int(item.get("line_number") or 1),str(item.get("issue_text") or "Bandit finding"),"راجع مصدر التحذير وأضف اختبارًا يثبت المعالجة."))
  except Exception as exc: bandit={"status":"error","error":type(exc).__name__}
 counts={x:sum(f["severity"]==x for f in findings) for x in ("critical","high","medium","low")}
 return json.dumps({"project":root.relative_to(WORKSPACE).as_posix(),"files_scanned":scanned,"findings_count":len(findings),"severity_counts":counts,"bandit":bandit,"findings":findings[:MAX_FINDINGS],"hermes_security_guidance":{"status":"adapted-into-vira","python_rules":len(PYTHON_HERMES_RULES),"javascript_rules":len(JAVASCRIPT_HERMES_RULES),"execution":"static-read-only"},"limits":["فحص static وليس إثباتًا لغياب الثغرات","لا يقرأ ملفات الأسرار أو قواعد البيانات أو السجلات","لا ينفذ اختبارات اختراق أو طلبات مدمرة"]},ensure_ascii=False,indent=2)

def vira_audit_dependencies(project_path: str) -> str:
 """Read-only pip-audit/npm audit; does not install or update packages."""
 root=_project_root(project_path); results=[]; pip_audit=shutil.which("pip-audit") or str(Path(sys.prefix)/"bin"/"pip-audit")
 if not Path(pip_audit).is_file(): pip_audit=""
 reqs=sorted(set(root.glob("requirements*.txt"))|set(root.glob("**/requirements*.txt")))
 for req in reqs:
  if not req.is_file() or req.is_symlink() or any(x.casefold() in BLOCKED_DIRS for x in req.relative_to(root).parts): continue
  if pip_audit:
   try:
    p=subprocess.run([pip_audit,"-r",str(req),"-f","json"],capture_output=True,text=True,timeout=150,check=False); data=json.loads(p.stdout or "[]")
    results.append({"manifest":req.relative_to(root).as_posix(),"tool":"pip-audit","status":"completed" if p.returncode in (0,1) else "error","advisories":sum(len(x.get("vulns") or []) for x in data if isinstance(x,dict))})
   except Exception as exc: results.append({"manifest":req.relative_to(root).as_posix(),"tool":"pip-audit","status":type(exc).__name__})
  else: results.append({"manifest":req.relative_to(root).as_posix(),"tool":"pip-audit","status":"not-installed"})
 locks=sorted(root.glob("**/package-lock.json"))
 for lock in locks:
  if any(x.casefold() in BLOCKED_DIRS for x in lock.relative_to(root).parts): continue
  if lock.is_file() and shutil.which("npm"):
   try:
    p=subprocess.run(["npm","audit","--json","--omit=dev"],cwd=lock.parent,capture_output=True,text=True,timeout=150,check=False); data=json.loads(p.stdout or "{}")
    results.append({"manifest":lock.relative_to(root).as_posix(),"tool":"npm-audit","status":"completed" if p.returncode in (0,1) else "error","vulnerabilities":data.get("metadata",{}).get("vulnerabilities",{})})
   except Exception as exc: results.append({"manifest":lock.relative_to(root).as_posix(),"tool":"npm-audit","status":type(exc).__name__})
 return json.dumps({"project":root.relative_to(WORKSPACE).as_posix(),"audits":results,"note":"لم يتم تثبيت أو تحديث أي حزمة."},ensure_ascii=False,indent=2)

def vira_audit_containers(project_path: str) -> str:
 """Review Docker/Compose config and run config validation only."""
 root=_project_root(project_path); findings=[]; checked=0
 for path in _files(root):
  if path.name not in {"Dockerfile","docker-compose.yml","docker-compose.yaml","compose.yml","compose.yaml"}: continue
  checked+=1
  try: lines=path.read_text(encoding="utf-8").splitlines()
  except (OSError,UnicodeDecodeError): continue
  checks=[("CONTAINER-PRIVILEGED","critical","privileged: true","تجنب privileged."),("CONTAINER-HOST-NET","high","network_mode: host","استخدم شبكة معزولة."),("CONTAINER-DOCKER-SOCKET","critical","/var/run/docker.sock","لا تعرض Docker socket."),("CONTAINER-CAP-ADD","high","cap_add:","قلل Linux capabilities."),("CONTAINER-UNSAFE-SECCOMP","high","seccomp=unconfined","أبقِ seccomp مفعّلًا."),("CONTAINER-WILDCARD-BIND","high","0.0.0.0:","استخدم loopback أو شبكة داخلية عند عدم الحاجة للنشر.")]
  for n,line in enumerate(lines,1):
   for rule,severity,token,fix in checks:
    if token in line.casefold(): findings.append(_finding(rule,severity,path,n,token,fix))
 compose=next((root/n for n in ("compose.yml","compose.yaml","docker-compose.yml","docker-compose.yaml") if (root/n).is_file()),None); validation="not-applicable"
 if compose and shutil.which("docker"):
  try:
   p=subprocess.run(["docker","compose","-f",str(compose),"config","--quiet"],cwd=root,capture_output=True,text=True,timeout=25,check=False); validation="valid" if p.returncode==0 else "invalid"
  except Exception as exc: validation=type(exc).__name__
 return json.dumps({"project":root.relative_to(WORKSPACE).as_posix(),"container_files":checked,"compose_validation":validation,"findings":findings[:MAX_FINDINGS]},ensure_ascii=False,indent=2)

def vira_check_local_http_security(url: str) -> str:
 """GET-only HTTP header check on localhost, without credentials."""
 parts=urlsplit(url.strip())
 if parts.scheme not in {"http","https"} or parts.hostname not in {"127.0.0.1","localhost","::1"} or parts.username or parts.password: raise ValueError("مسموح فقط بعنوان HTTP(S) على localhost/127.0.0.1/::1.")
 if parts.port is None or not 1<=parts.port<=65535: raise ValueError("يجب تحديد منفذ محلي صالح.")
 class _NoRedirect(HTTPRedirectHandler):
  def redirect_request(self, req, fp, code, msg, headers, newurl):
   return None
 try:
  opener=build_opener(_NoRedirect)
  with opener.open(Request(url,headers={"User-Agent":"VIRA-Local-Security-Audit/1.0"},method="GET"),timeout=8) as r:
   h={k.casefold():v for k,v in r.headers.items()}
   checks={k:("present" if k in h else ("not-applicable-http" if k=="strict-transport-security" and parts.scheme=="http" else "missing")) for k in ("content-security-policy","x-content-type-options","x-frame-options","referrer-policy","strict-transport-security")}
   return json.dumps({"url":f"{parts.scheme}://{parts.hostname}:{parts.port}{parts.path or '/'}","status_code":r.status,"security_headers":checks,"method":"GET","authenticated":False},ensure_ascii=False,indent=2)
 except Exception as exc: return json.dumps({"url":f"{parts.scheme}://{parts.hostname}:{parts.port}","status":"unavailable","error":type(exc).__name__},ensure_ascii=False)

async def submit_vira_security_finding(title: str,severity: str,affected_path: str,evidence: str,impact: str,remediation: str,acceptance_test: str) -> str:
 """Queue evidence-backed finding for BIXO; no source code is changed."""
 severity=severity.strip().casefold()
 if severity not in {"critical","high","medium","low"}: raise ValueError("severity must be critical/high/medium/low")
 title=title.strip()[:240]; affected_path=affected_path.strip()[:500]
 evidence,impact,remediation,acceptance_test=(x.strip()[:3500] for x in (evidence,impact,remediation,acceptance_test))
 if not all((title,affected_path,evidence,impact,remediation,acceptance_test)): raise ValueError("العنوان والمسار والدليل والأثر والمعالجة واختبار القبول كلها مطلوبة.")
 from shared.sira.rag import record_task
 from app.config import Settings
 db=Settings().database_url or "postgresql:///bixoheroai_orchestrator?user=basil"
 detail=f"VIRA security finding\nSeverity: {severity.upper()}\nAffected: {affected_path}\nEvidence: {evidence}\nImpact: {impact}\nRemediation: {remediation}\nAcceptance test: {acceptance_test}\nPolicy: VIRA is read-only; BIXO implements only after BASILLIO/owner approval, then VIRA independently retests."
 task_id=await record_task(db,title=f"[VIRA][{severity.upper()}] {title}",detail=detail,source="vira",source_ref=f"vira:{severity}:{affected_path}:{title}",assigned_to="bixo",metadata={"created_by":"vira","severity":severity,"status":"open","requires_owner_approval_for_sensitive_changes":True,"acceptance_criteria_required":True})
 return f"VIRA finding #{task_id} queued for BIXO review. No code was changed."

async def list_vira_security_findings(status: str="open",limit: int=30) -> str:
 from shared.sira.rag import list_tasks
 from app.config import Settings
 db=Settings().database_url or "postgresql:///bixoheroai_orchestrator?user=basil"
 rows=await list_tasks(db,status=status or "open",limit=max(1,min(int(limit),100)))
 found=[r for r in rows if r.get("source")=="vira" or str(r.get("title","")).startswith("[VIRA]")]
 return json.dumps({"assigned_to":"bixo","count":len(found),"findings":found},ensure_ascii=False,indent=2)

def register_vira_tools(agent):
 tools=(
 ("vira_scan_project","فحص ثابت لكود المشروع بحثًا عن مخاطر AppSec/OWASP والأسرار دون كشف القيم أو تعديل الملفات.",vira_scan_project,180),
 ("vira_audit_dependencies","تدقيق dependencies عبر pip-audit وnpm audit إن توفرا؛ قراءة فقط ولا يثبت أو يحدث الحزم.",vira_audit_dependencies,180),
 ("vira_audit_containers","مراجعة Dockerfile وCompose والتحقق من صحة الإعداد دون تشغيل الحاويات.",vira_audit_containers,45),
 ("vira_check_local_http_security","فحص GET فقط لرؤوس الأمان لخدمة localhost دون بيانات اعتماد أو استغلال.",vira_check_local_http_security,12),
 ("submit_vira_security_finding","سجل نتيجة أمنية بالدليل والشدة والأثر والمعالجة واختبار القبول وأسندها إلى BIXO؛ لا تنفذ إصلاحًا.",submit_vira_security_finding,30),
 ("list_vira_security_findings","اعرض نتائج VIRA المفتوحة أو المغلقة المسندة إلى BIXO.",list_vira_security_findings,30),
 )
 for name,desc,fn,timeout in tools: agent.tool_plain(name=name,description=desc,timeout=timeout,retries=0)(fn)

