# BIXOHEROAI Media Studio

## Egyptian Arabic TTS

Install `edge-tts` into the project virtual environment:

```bash
.venv/bin/pip install -r apps/media-studio/requirements.txt
.venv/bin/python apps/media-studio/tts.py "النص المراد تحويله لصوت" data/media/narration.mp3 --voice salma
```

Voices:
- `salma`: `ar-EG-SalmaNeural` (female Egyptian Arabic)
- `shakir`: `ar-EG-ShakirNeural` (male Egyptian Arabic)

**Privacy:** Edge TTS is an online service. The narration text is sent to Microsoft's service for synthesis. Do not send confidential customer, financial, or personal data unless the user explicitly approves.

## FFmpeg slideshow

Put images in a folder and create narration audio first:

```bash
.venv/bin/python apps/media-studio/render_slideshow.py data/media/images data/media/narration.mp3 data/media/output.mp4 --size 1080x1920
```

The default output is vertical 9:16 at 30 fps. Use `--size 1920x1080` for landscape. FFmpeg is required and is installed on this Fedora device.

## Safety

Generated media is saved under the path explicitly supplied by the user. Never overwrite an existing source or final render without a backup and confirmation.
