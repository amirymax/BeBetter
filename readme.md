# **BeBetter - Stronger. Smarter. Better**

BeBetter is an engaging platform designed to help users unlock their full potential through structured levels and stages. The project combines mental and physical exercises to promote consistent self-improvement and personal growth.

## **Features**
- 🧠 **Personalized Tasks:** Levels tailored to individual preferences, including mental challenges like reading and quizzes, and physical tasks like push-ups and running.
- 📊 **Progress Tracking:** Users can view their achievements, current levels, and completed tasks on a dynamic dashboard.
- 🤖 **Seamless Integration:** A Telegram bot verifies task completion, including AI-based video analysis for physical exercises.
- 💡 **Motivational Design:** Each level is enhanced with inspiring quotes and resources, making the journey rewarding and fun.

## Local development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # DJANGO_DEBUG=1 for local work
python manage.py migrate
python manage.py runserver
pytest                        # run tests
```

## API (v1, habit tracker)

Auth: `Authorization: Bearer <token>`. Optional `X-Timezone: <IANA name>` (e.g. `Asia/Dushanbe`) so "today" matches the user's clock. `Accept-Language: ru` or `en` sets the language of error messages and of the bot's replies (translations in `locale/`; after changing strings run `makemessages -l ru` then `compilemessages`).

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/auth/register/` | `first_name, username, password` | 202 `{key, telegram_url, bot_username, expires_at}` — open `telegram_url`, user presses Start in @BeBetterYou_bot |
| GET | `/api/auth/telegram/{key}/` | | `{purpose, status, reason, expires_at}`; status `pending\|verified\|rejected\|expired\|used`. Verified sign-up → also `{token, user}` (once) |
| POST | `/api/auth/password-reset/` | `username` | 202 `{key, telegram_url, bot_username, expires_at}` (same answer for unknown usernames) |
| POST | `/api/auth/password-reset/confirm/` | `key, password` | `{token, user}` (after the bot confirmed; logs out other sessions) |
| POST | `/api/auth/telegram/miniapp/` | `init_data` (Telegram.WebApp.initData), optional `signup: {first_name, username, password}` | linked → `{status:"ok", token, user}`; not linked → `{status:"needs_signup", telegram:{first_name, username}}`; with `signup` → 201 `{status:"ok", token, user}`; bad data → 401 |
| POST | `/api/auth/login/` | `username, password` | `{token, user}` |
| POST | `/api/auth/logout/` | | 204 |
| GET / PATCH / DELETE | `/api/auth/me/` | PATCH: `first_name?, username?, password?`; DELETE: `password, unsubscribe?` (true = also remove from the bot mailing list) | `User` (`id, username, first_name, telegram_username`) |
| GET | `/api/habits/?archived=false\|true` | | `Habit[]` |
| POST | `/api/habits/` | `name, emoji, color, schedule_type, weekdays, goal_days?, game?` | `Habit` |
| GET / PATCH / DELETE | `/api/habits/{id}/` | | `Habit` |
| GET | `/api/today/?date=YYYY-MM-DD` | | `[{habit, done}]` |
| PUT | `/api/habits/{id}/logs/{YYYY-MM-DD}/` | `done` | `{date, done, current_streak, best_streak, goal_days, goal_progress, new_achievement}` — `new_achievement` is a `Badge` the moment a goal is reached, else `null` |
| GET | `/api/habits/{id}/stats/` | | `{current_streak, best_streak, completion_rate_30d, history[{date, done, due}]}` — `history` runs from the launch day (2026-11-30, or the habit's start if earlier) to today |
| POST | `/api/habits/reorder/` | `ids[]` | `204` — sets the order of the user's habits (lists and Today follow it; ids not sent keep their order after these; new habits go last) |
| GET | `/api/achievements/` | | `Badge[]` newest first: `{id, habit_id (null if the habit was deleted), habit_name, emoji, goal_days, tier, achieved_on, next_goal}` |
| GET / PATCH | `/api/ranking/?period=week\|month\|all` | PATCH: `visible` (opt in/out) | `{period, top[{rank, name, username, points, is_me}] (top 50), me{rank, points, visible}, participants}` |
| GET | `/api/games/` | — | `[{game, level, lower_is_better, best, today_best, last, plays}]` for `memory`, `numbers`, `sudoku` (ms, lower wins), `colors` (points); sudoku has one entry per `level` (`easy`, `medium`, `hard`), `jigsaw` one summary entry (plays summed; per-level bests from its own endpoint), other games `level: null`; nulls before the first play |
| GET | `/api/games/jigsaw/levels/` | — | `{total, solved, levels[{level, grid (pieces per side), image, thumb (paths under /static/), author, source, unlocked, best (ms), plays}]}` — level 1 is open, each solved level opens the next |
| POST | `/api/games/<game>/start/` | `level?` (as below) when the round's clock starts | `201 {session}` — send it with the result to get on the game board; one use, expires after 30 days for sudoku/jigsaw, 25 h otherwise |
| GET | `/api/games/ranking/?game=<game>&level=` | sudoku `level` easy\|medium\|hard (default medium) | `{game, level, lower_is_better, top[{rank, name, username, score, levels, is_me}] (top 50), me{rank, score, levels, visible}, participants}` — same opt-in as `/api/ranking/`; only checked results; jigsaw: `levels` solved with a checked time, `score` their total ms (more levels first, then less time); `levels` null for other games |
| POST | `/api/games/<game>/` | `session?` + `score` (int; sudoku also `level`: easy\|medium\|hard, default medium; jigsaw `level`: 1–N, must be unlocked, 3000–86400000 ms; memory/numbers 3000–3600000 ms, sudoku 20000–86400000 ms, colors 0–500) | same record + `new_best`, `new_today_best`, `completed_habits[{habit: Habit, new_achievement: Badge\|null}]` (active habits linked to this game, due today and not yet done, ticked by this finish). Also `ranked` (the result as the server checked it via `session`: sudoku and jigsaw use active milliseconds from the app (at most elapsed + 3 s), memory and numbers never faster than the real time since start minus 3 s, breaks included; colors only if the round lasted ≥ 42 s; null without a valid session) and `new_ranked_best`. Game results never count toward habit ranking points |
| GET | `/api/tasks/?date=YYYY-MM-DD` | — | `[Task]` of that day: `{id, title, date, time ("HH:MM"\|null), done, pinned, position, created_at}`; pinned first, then time and position until manually reordered, then position within each group |
| POST | `/api/tasks/reorder/` | `date`, `ids` (all task IDs for this day exactly once) | `204` |
| GET | `/api/tasks/overdue/` | — | `[Task]` not done, dated before today in the user's timezone (oldest first, max 50) |
| POST | `/api/tasks/` | `title` (1–200 chars, trimmed), `date`, `time?` | `201 Task` (added last in its day) |
| PATCH | `/api/tasks/<id>/` | any of `title`, `date`, `time`, `done`, `pinned` | `Task`; a new `date` moves it to the end of that day. Tasks never count toward ranking points |
| DELETE | `/api/tasks/<id>/` | — | `204` |
| GET / PATCH | `/api/reminders/` | PATCH: `enabled?` (bot), `push_enabled?` (browser), `interval_hours? (2\|3\|4\|6), start_hour?, end_hour? (0–23, local time), timezone?` | `{enabled, push_enabled, interval_hours, start_hour, end_hour, timezone, telegram_connected, push_available, push_devices}` |
| GET | `/api/push/key/` (no auth) | | `{public_key}` — VAPID key for `PushManager.subscribe({applicationServerKey})`; `null` if push is not configured |
| POST | `/api/push/subscribe/` | `PushSubscription.toJSON()` = `{endpoint, keys: {p256dh, auth}}` | 201 new / 200 already known |
| POST | `/api/push/unsubscribe/` | `endpoint` | 204 |
| POST | `/api/push/test/` | | `{sent}` — test notification to all of the user's devices |

`Habit` = `{id, name, emoji, color, schedule_type, weekdays, archived, created_at, current_streak, best_streak, goal_days, goal_progress, goal_reached, next_goal, badges[{goal_days, tier}], game}` — `game` (`memory|numbers|colors|sudoku|jigsaw` or `null`) links the habit to a mini game: finishing a round ticks it for today.

Goals: `goal_days` (1–365 or `null`) = keep the habit N scheduled days in a row (the current streak). When the streak reaches it, the user earns a badge (once per habit and goal) and the goal moves on by itself to `next_goal` (7 → 14 → 21 → 30 → 60 → 100 → 200 → 300 → 365; 365 stays); the streak keeps counting toward it. Unticking the same day takes the badge back and puts the goal back; a later broken streak doesn't. Setting a goal at or below the current streak earns it right away (and moves on). Suggested goals: 7, 14, 21, 30, 60, 100; `next_goal` is the one to offer after the current goal. Badge `tier`: bronze < 14 days, silver 14–29, gold 30–99, diamond 100+.

Ranking: opt-in (`visible`, off by default); the first name, username and points are shown (the app warns before joining), habits never. Points: +1 per habit ticked (max 10 per day) + `goal_days` for each badge on a milestone goal (7, 14, 21, 30, 60, 100, 200, 300, 365; custom goals give no points). Periods end on the viewer's today: last 7 days, last 30 days, all time. Equal points share a rank; people with 0 points aren't listed.

Usernames are case-insensitive and stored in lowercase ("Amiri" → "amiri"); login and reset accept any case.

Errors: `{detail}` or `{field: [messages]}`. Sign-up and reset starts are limited to 10/hour per IP (429).

Reminders: the bot messages users at fixed local times (default 9, 12, 15, 18, 21) when they still have unfinished habits today. The time zone and language are learned from `X-Timezone` / `Accept-Language` on any authenticated request, so a user gets reminders only after the app has sent their time zone once. Each message has an "Open BeBetter" button and a "Turn off reminders" button; `/reminders` in the bot shows the state. Browser notifications (Web Push) go to every device the user subscribed, at the same times; logout removes the user's devices. Keys: `manage.py vapid_keys` → `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` in `.env` (generate once: new keys invalidate all subscriptions). Sent by `manage.py send_reminders` (`--dry-run` to preview), run every 10 minutes by `bebetter-reminders.timer`.

Telegram: one Telegram account per BeBetter account; required to sign up. Webhook: `POST /api/telegram/webhook/` (checked with `TELEGRAM_WEBHOOK_SECRET`), set by `manage.py telegram_webhook`.

## Production (bebetter.site)

Runs on one Ubuntu VPS, no Docker. Files in `deploy/`:

- `nginx-bebetter.conf`: `/api/`, `/admin/`, `/static/` go to Django (gunicorn on `127.0.0.1:8100`), everything else goes to the frontend (Node SSR on `127.0.0.1:3100`). TLS is handled by certbot, with Cloudflare in front.
- `bebetter-api.service`, `bebetter-web.service`: systemd units, running as the `bebetter` user.
- `bebetter-reminders.service` + `.timer`: sends due habit reminders every 10 minutes (`systemctl list-timers bebetter-reminders.timer`; logs: `journalctl -u bebetter-reminders`).
- `deploy.sh`: installed as `/usr/local/bin/bebetter-deploy`. It pulls `main`, installs dependencies, migrates and builds, then restarts the service. The frontend is rolled back if it doesn't come up.
- `nginx-cloudflare-realip.conf` (in `/etc/nginx/conf.d/`): real visitor IPs behind Cloudflare. Refresh if Cloudflare changes its ranges (https://www.cloudflare.com/ips/).
- Admin: `/admin/` (staff accounts). Staff with a linked Telegram can send `/admin` to the bot: it answers with a one-time login link to the panel (valid 5 minutes, no password). Statistics dashboard: `/admin/stats/`. Mailing list: Admin → Bot subscribers (CSV export action).
- Postgres 18 (apt) database `bebetter`. Secrets are in `/srv/bebetter/backend/.env` on the server only.

Auto-deploy: a push to `main` runs the GitHub Actions `deploy` job. It connects over SSH as `bebetter` with a key that can only run `bebetter-deploy backend` (or `frontend` for the frontend repo).
Manual deploy on the server: `sudo -u bebetter bebetter-deploy backend|frontend|all`.
