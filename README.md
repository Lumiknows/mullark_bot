# Mullark Bot

Telegram bot ([@mullark_bot](https://t.me/mullark_bot)) for engineering automation across multiple GitHub repos.

- **Daily changes** — fast GitHub API digest (seconds), silent if no activity
- **Weekly bug scan** — Cursor cloud agents (Monday 9 AM), silent if no critical bugs
- **Natural language chat** — no slash commands required
- **HTML formatting** — bold headlines, clean structure in Telegram

## Chat examples (no slashes)

```
scan every repository for bugs
give me daily reports on every repository
report on Ayers Lechon System
status
```

Slash shortcuts still work: `/scan` `/digest` `/check` `/status`

## Schedule (default)

| Job | When | Behavior |
|-----|------|----------|
| Daily digest | 10:00 Asia/Manila | Commits + merged PRs from last 24h; **no message if all repos quiet** |
| Weekly scan | Monday 9:00 Asia/Manila | Critical bug scan on repos **changed in last 7 days**; silent if clean |

Configure in [`config/repos.yaml`](config/repos.yaml) under `schedule:`.

## Quick start

```powershell
cd mullark_bot
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
cp .env.example .env
# Edit .env and config/repos.yaml
python -m bot.main
```

## Environment

| Variable | Required | Description |
|----------|----------|-------------|
| `TELEGRAM_BOT_TOKEN` | Yes | Bot token from BotFather |
| `ALLOWED_TELEGRAM_USER_IDS` | Yes | Your Telegram user ID |
| `CURSOR_API_KEY` | Yes | For weekly/manual bug scans |
| `GITHUB_TOKEN` | Yes | Fast daily digest + MEMORIES.md |
| `DIGEST_TZ` | No | Default `Asia/Manila` |
| `DIGEST_USE_CURSOR` | No | `true` to use slow Cursor digest instead of GitHub API |

## Architecture

```
Chat message → intent.py → orchestrator
                              ├─ run_changes_digest (GitHub API, fast)
                              └─ run_scan (Cursor API, heavy)

Telegram ← telegram_format.py (HTML) ← message_gate.py
```

## Commands vs chat

| Intent | Chat example | Cursor? | Speed |
|--------|--------------|---------|-------|
| Daily report all | "daily reports on every repo" | No | ~seconds |
| Daily report one | "report on ayers lechon" | No | ~seconds |
| Bug scan all | "scan every repository for bugs" | Yes | ~minutes/repo |
| Bug scan one | "scan social grind for bugs" | Yes | ~5-15 min |
| Status | "status" | No | instant |

## MEMORIES.md

Per-repo bug registry on GitHub. Internal update blocks are stripped from Telegram messages automatically.

## Deploy

```bash
docker build -t mullark-bot .
docker run -d --env-file .env --name mullark mullark-bot
```

Bot must run 24/7 for scheduled jobs.

## License

MIT
