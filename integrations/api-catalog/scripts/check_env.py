#!/usr/bin/env python3
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except Exception:
    pass

keys = {
    "Tavily": "TAVILY_API_KEY",
    "GitHub": "GITHUB_TOKEN",
    "Hugging Face": "HF_TOKEN",
    "OpenRouter": "OPENROUTER_API_KEY",
    "Gemini": "GEMINI_API_KEY",
    "EGX licensed vendor": "EGX_DATA_API_KEY",
}
for label, key in keys.items():
    print(f"{label}: {'configured' if os.getenv(key) else 'not configured'}")
print("No credentials were printed and no external API requests were made.")
