"""Arabic text-to-speech using Microsoft Edge's online neural voices."""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import edge_tts

VOICES = {"salma": "ar-EG-SalmaNeural", "shakir": "ar-EG-ShakirNeural"}

async def synthesize(text: str, output: Path, voice: str, rate: str = "+0%") -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(str(output))

def main() -> None:
    parser=argparse.ArgumentParser(description="Generate Egyptian Arabic narration")
    parser.add_argument("text", help="Text to speak")
    parser.add_argument("output", type=Path)
    parser.add_argument("--voice", choices=VOICES, default="salma")
    parser.add_argument("--rate", default="+0%", help="For example +5%% or -10%%")
    args=parser.parse_args()
    asyncio.run(synthesize(args.text,args.output,VOICES[args.voice],args.rate))
    print(f"AUDIO_CREATED {args.output}")
    print("NOTICE: narration text is sent to the online Edge TTS service.")

if __name__=="__main__": main()
