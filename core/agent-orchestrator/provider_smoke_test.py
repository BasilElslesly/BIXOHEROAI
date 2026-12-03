import asyncio
import os
from pathlib import Path

from app.config import Settings
from pydantic_ai import Agent

FILES = [
"/home/basil/.config/bixoheroai/gemini.env",
"/home/basil/.config/bixoheroai/openai.env",
"/home/basil/.config/bixoheroai/openrouter.env",
"/home/basil/BIXOHEROAI/core/agent-orchestrator/.env",
]
for fn in FILES:
    try:
        for line in Path(fn).read_text().splitlines():
            line=line.strip()
            if not line or line.startswith("#") or "=" not in line: continue
            k,v=line.split("=",1)
            os.environ[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError: pass

s=Settings()
results=[]
async def main():
    # Test Gemini using the same primary model configuration as BIXO.
    tests=[]
    if s.cloud_api_key and s.cloud_model:
        from pydantic_ai.models.google import GoogleModel
        from pydantic_ai.providers.google import GoogleProvider
        tests.append(("Google Gemini", s.cloud_model, GoogleModel(s.cloud_model, provider=GoogleProvider(api_key=s.cloud_api_key))))
    # OpenAI: enable only in this in-memory test instance; no persistent setting changes.
    if s.openai_api_key:
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider
        tests.append(("OpenAI", s.openai_model, OpenAIChatModel(s.openai_model, provider=OpenAIProvider(base_url=s.openai_base_url, api_key=s.openai_api_key))))
    # OpenRouter: use the first configured free general model.
    if s.openrouter_api_key and s.openrouter_enabled:
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider
        mid="nvidia/nemotron-3.5-lightning:free"
        tests.append(("OpenRouter", mid, OpenAIChatModel(mid, provider=OpenAIProvider(base_url=s.openrouter_base_url, api_key=s.openrouter_api_key))))
    for name, model_id, model in tests:
        try:
            agent=Agent(model, output_type=str, instructions="You are BIXO. Reply briefly in Egyptian Arabic.")
            r=await agent.run("صباح الخير. رد بجملة قصيرة تؤكد أنك متصل.")
            answer=str(r.output).strip().replace("\n"," ")[:240]
            print(f"{name}: PASS | model={model_id} | reply={answer}")
        except Exception as e:
            print(f"{name}: FAIL | model={model_id} | error={type(e).__name__}: {str(e)[:300]}")
asyncio.run(main())
