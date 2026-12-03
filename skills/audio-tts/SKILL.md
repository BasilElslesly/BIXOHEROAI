---
name: audio-tts
description: Create Egyptian Arabic narration from approved text using Edge TTS voices.
---
# Audio TTS

Run the verified script with the BIXO runtime environment:

/home/basil/.local/share/bixoheroai/venv/bin/python /home/basil/BIXOHEROAI/apps/media-studio/tts.py "النص المعتمد" /home/basil/BIXOHEROAI/data/media/output/narration.mp3 --voice salma

- Female Egyptian Arabic: ar-EG-SalmaNeural
- Male Egyptian Arabic: ar-EG-ShakirNeural
- Requires the edge-tts Python package and /usr/bin/ffmpeg for later media assembly.

The synthesis service sends the narration text to Microsoft's Edge TTS service. Do not send confidential data without explicit consent. Save generated audio only to an approved output path. Never overwrite source assets.
