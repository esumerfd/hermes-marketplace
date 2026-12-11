---
name: discord-skill
---
# discord-skill

Discord gateway capability for `hermes-discord` product sessions. The bot
itself runs as a background service inside the hermes container (eds-machines
product `hermes-discord`); this skill carries the session-side declaration:
which secrets the session needs and how they are delivered.

## Secrets (names only — values never appear in this repo)

| env var | tier | notes |
|---|---|---|
| DISCORD_BOT_TOKEN | T2 session-delivered | bot token; piped to session tmpfs at launch, wiped after |
| DISCORD_GUILD_ID | T2 session-delivered | server id |
| DISCORD_CHANNEL_IDS | T2 session-delivered, optional | comma-separated channel allowlist |

Never echo token values into chat, logs, or commits (eds-machines hygiene
bar). The Discord gateway connection is a WebSocket — it cannot ride an
injectable header, which is why these are T2 (design §6.6), not T1.