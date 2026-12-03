---
name: ffmpeg-automation
description: Assemble user-approved media into videos and transcode audio/video with FFmpeg.
---
# FFmpeg Automation

Use `apps/media-studio/render_slideshow.py` for narrated image sequences.

Default social output: vertical 1080x1920, H.264 video, AAC audio, 30 fps. Landscape: 1920x1080.

- Inspect input media with ffprobe before processing.
- Never overwrite source assets.
- Keep a manifest of inputs and output.
- Use temporary concat files and remove them after rendering.
- Check output duration, dimensions, codecs, and audio stream with ffprobe.
- Do not publish or upload media without explicit approval.