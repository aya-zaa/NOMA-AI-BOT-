# NOMA-AI-BOT

Telegram bot with two strictly separated jobs:

1. **AI deals (owner only)** — `noma_bot.py` collects official free AI
   offers from RSS sources, filters them with Gemini, and sends them only
   to the owner's private chat. The `/deals` command answers only the owner.
2. **Daily programming post (owner + friend)** — `programming_post.py`
   designs one Arabic programming post per day (1080×1350 slides; the\n   number of slides follows the topic, caption
   and hashtags ready to copy) and sends it privately to the owner and her
   friend, who publish it manually on their shared programming account.
   Categories rotate daily: tip, common mistake, shortcut, question,
   term, before/after code, and learning advice. If Gemini is unavailable,
   a built-in topic bank keeps the daily post going.

## Schedule

- AI deals: daily at 08:00 UTC (`.github/workflows/daily_ai_deals.yml`)
- Programming post: cron daily at 07:00 UTC / 08:00 Algeria time;\n  a manual workflow run always sends a post immediately
  (`.github/workflows/daily_programming_post.yml`)

## Secrets (GitHub Actions)

| Secret | Purpose |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Bot token from BotFather |
| `TELEGRAM_CHAT_ID` | Owner's chat — receives AI deals and programming posts |
| `FRIEND_TELEGRAM_CHAT_ID` | Friend's chat — receives programming posts only |
| `GEMINI_API_KEY` | Gemini API key |

The friend must open the bot and press **Start** once before it can message
her. State files (`seen_offers.json`, `post_state.json`) prevent duplicate
sends.
