import asyncio
import os
import shlex
import subprocess
from pathlib import Path

from app.config import Settings
from pydantic_ai import Agent

for fn in ["/home/basil/.config/bixoheroai/gemini.env","/home/basil/.config/bixoheroai/openrouter.env","/home/basil/BIXOHEROAI/core/agent-orchestrator/.env"]:
    try:
        for line in Path(fn).read_text().splitlines():
            line=line.strip()
            if line and not line.startswith("#") and "=" in line:
                k,v=line.split("=",1); os.environ[k.strip()]=v.strip().strip('"').strip("'")
    except FileNotFoundError: pass
# Read the service's effective Environment privately; never print values.
raw=subprocess.check_output(["systemctl","--user","show","bixoheroai-agent-orchestrator.service","-p","Environment","--value"],text=True)
for token in shlex.split(raw):
    if "=" in token:
        k,v=token.split("=",1); os.environ[k]=v
s=Settings()
async def main():
    if not s.cloud_api_key or not s.cloud_model:
        print("Google Gemini: NOT_CONFIGURED_IN_EFFECTIVE_SETTINGS")
        return
    from pydantic_ai.models.google import GoogleModel
    from pydantic_ai.providers.google import GoogleProvider
    model=GoogleModel(s.cloud_model,provider=GoogleProvider(api_key=s.cloud_api_key))
    try:
        result=await Agent(model,output_type=str,instructions="You are BIXO. Reply briefly in Egyptian Arabic.").run("صباح الخير. رد بجملة قصيرة تؤكد أنك متصل.")
        print(f"Google Gemini: PASS | model={s.cloud_model} | reply={str(result.output).strip()[:240]}")
    except Exception as e:
        print(f"Google Gemini: FAIL | model={s.cloud_model} | error={type(e).__name__}: {str(e)[:300]}")
asyncio.run(main())
