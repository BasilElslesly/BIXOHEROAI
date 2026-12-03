# Private Telegram channel

This adapter polls Telegram and forwards text messages to the existing BIXOHEROAI
Agent Orchestrator. It does not expose a public port or accept group messages.

## Owner web chat (password-authenticated)

`web_chat.py` serves a mobile-friendly owner page on port 8035 and proxies to the
Agent Orchestrator. Every data endpoint (`/api/chat`, `/api/memory/search`,
`/api/memory/status`) requires a signed session cookie issued after a password
check, so the memory store is never readable anonymously.

1. Create the password file (keep it out of Git, mode 600):

   ```bash
   install -m 600 /dev/null ~/.config/bixoheroai/web-chat.env
   printf 'BIXOHEROAI_WEB_PASSWORD=%s\n' 'choose-a-long-unique-password' > ~/.config/bixoheroai/web-chat.env
   ```

2. Optional settings in the same file: `BIXOHEROAI_WEB_SESSION_TTL_SECONDS`
   (default 43200 = 12h), `BIXOHEROAI_WEB_SESSION_SECRET` (defaults to the
   password), and `BIXOHEROAI_WEB_ORCHESTRATOR_URL` (default
   `http://127.0.0.1:8034`).
3. Install and start the unit:

   ```bash
   cp apps/assistant/bixo-web-chat.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now bixo-web-chat.service
   ```

4. From the phone open `http://<device-lan-ip>:8035` and enter the password.
   Five wrong attempts lock that client for five minutes.

Without `BIXOHEROAI_WEB_PASSWORD` the service fails closed with HTTP 503 and the
unit refuses to start; there is no unauthenticated mode. Plain HTTP on the LAN
does not encrypt the password, so prefer a trusted network or a VPN tunnel.

## Security

- Set `TELEGRAM_ALLOWED_USER_ID` to the numeric Telegram user ID of the owner.
- Both sender ID and private chat ID must match that allowlist.
- Keep the BotFather token in a mode-600 environment file, never in Git.
- The bot does not execute commands directly. The orchestrator returns answers
  and proposed actions; publishing, messaging, payments, and trading remain
  approval-gated.
- Customer messaging is not enabled. Later, add a separate customer-channel
  adapter and tenant-scoped user IDs/memory rather than relaxing this allowlist.

## Setup

1. In Telegram, open **@BotFather**, send `/newbot`, and create a bot.
2. Copy the token locally. Do not send it in this chat.
3. Open **@userinfobot** to obtain your numeric Telegram user ID.
4. Create `~/.config/bixoheroai/telegram.env` from `telegram.env.example`,
   replace both values, and set permissions to `600`.
5. Install the user service from `bixoheroai-telegram.service`, reload systemd,
   then enable and start `bixoheroai-telegram.service`.
6. Open your new bot, press Start, and send `/help`.

The first version supports text only. Files, images, voice, customer inboxes,
and publishing workflows are separate follow-on features.
