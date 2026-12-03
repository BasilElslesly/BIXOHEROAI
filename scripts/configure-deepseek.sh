#!/usr/bin/env bash
set -euo pipefail
CONFIG_DIR="$HOME/.config/bixoheroai"
SECRET_FILE="$CONFIG_DIR/deepseek.env"
DROPIN_DIR="$HOME/.config/systemd/user/bixoheroai-agent-orchestrator.service.d"
DROPIN="$DROPIN_DIR/20-deepseek.conf"
mkdir -p "$CONFIG_DIR" "$DROPIN_DIR"
chmod 700 "$CONFIG_DIR" "$DROPIN_DIR"
read -rsp "Paste DeepSeek API key (input hidden): " KEY
printf '\n'
if [[ -z "$KEY" || "$KEY" == *$'\n'* || "$KEY" == *$'\r'* ]]; then
  echo "Invalid or empty API key." >&2
  unset KEY
  exit 1
fi
echo "Validating DeepSeek API key and model before changing BIXO..."
DEEPSEEK_API_KEY="$KEY" /home/basil/.local/share/bixoheroai/venv/bin/python - <<'PYTEST'
import os
from openai import OpenAI
client = OpenAI(api_key=os.environ["DEEPSEEK_API_KEY"], base_url="https://api.deepseek.com", timeout=45)
r = client.chat.completions.create(
    model="deepseek-flash",
    messages=[{"role":"user","content":"Reply with exactly: JARVIS_CONNECTION_OK"}],
    stream=False,
    max_tokens=32,
    reasoning_effort="high",
    extra_body={"thinking":{"type":"enabled"}},
)
answer = (r.choices[0].message.content or "").strip()
if not answer:
    raise SystemExit("DeepSeek returned an empty response.")
print("DeepSeek API test: OK")
print("Model:", r.model)
print("Response:", answer[:160])
PYTEST
umask 077
printf 'BIXOHEROAI_CLOUD_API_KEY=%s\n' "$KEY" > "$SECRET_FILE"
unset KEY
chmod 600 "$SECRET_FILE"
cat > "$DROPIN" <<'UNIT'
[Service]
EnvironmentFile=%h/.config/bixoheroai/deepseek.env
Environment=BIXOHEROAI_MODEL_PROVIDER=openai-compatible
Environment=BIXOHEROAI_CLOUD_BASE_URL=https://api.deepseek.com
Environment=BIXOHEROAI_CLOUD_MODEL=deepseek-flash
UNIT
chmod 600 "$DROPIN"
systemctl --user daemon-reload
echo "Secret stored with mode 600. Restarting BIXO orchestrator..."
systemctl --user restart bixoheroai-agent-orchestrator.service
for i in {1..30}; do
  if curl -fsS http://127.0.0.1:8034/health >/dev/null; then
    echo "Orchestrator health: OK"
    break
  fi
  sleep 2
done
curl -fsS http://127.0.0.1:8034/health >/dev/null
echo "Starting private Telegram adapter..."
systemctl --user restart bixoheroai-telegram.service
sleep 2
systemctl --user --no-pager --full status bixoheroai-agent-orchestrator.service bixoheroai-telegram.service | sed -E 's/(DEEPSEEK_API_KEY|CLOUD_API_KEY|TOKEN|SECRET)=[^ ]+/\1=[REDACTED]/g'
