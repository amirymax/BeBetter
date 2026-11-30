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

Auth: `Authorization: Bearer <token>`. Optional `X-Timezone: <IANA name>` (e.g. `Asia/Dushanbe`) so "today" matches the user's clock.

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/auth/register/` | `first_name, username, password` | `{token, user}` |
| POST | `/api/auth/login/` | `username, password` | `{token, user}` |
| POST | `/api/auth/logout/` | | 204 |
| GET / PATCH / DELETE | `/api/auth/me/` | PATCH: `first_name?, username?, password?`; DELETE: `password` | `User` |
| GET | `/api/habits/?archived=false\|true` | | `Habit[]` |
| POST | `/api/habits/` | `name, emoji, color, schedule_type, weekdays` | `Habit` |
| GET / PATCH / DELETE | `/api/habits/{id}/` | | `Habit` |
| GET | `/api/today/?date=YYYY-MM-DD` | | `[{habit, done}]` |
| PUT | `/api/habits/{id}/logs/{YYYY-MM-DD}/` | `done` | `{date, done, current_streak, best_streak}` |
| GET | `/api/habits/{id}/stats/` | | `{current_streak, best_streak, completion_rate_30d, history[{date, done, due}]}` |

Errors: `{detail}` or `{field: [messages]}`.

## Production (bebetter.site)

Runs on one Ubuntu VPS, no Docker. Files in `deploy/`:

- `nginx-bebetter.conf`: `/api/`, `/admin/`, `/static/` go to Django (gunicorn on `127.0.0.1:8100`), everything else goes to the frontend (Node SSR on `127.0.0.1:3100`). TLS is handled by certbot, with Cloudflare in front.
- `bebetter-api.service`, `bebetter-web.service`: systemd units, running as the `bebetter` user.
- `deploy.sh`: installed as `/usr/local/bin/bebetter-deploy`. It pulls `main`, installs dependencies, migrates and builds, then restarts the service. The frontend is rolled back if it doesn't come up.
- `nginx-cloudflare-realip.conf` (in `/etc/nginx/conf.d/`): real visitor IPs behind Cloudflare. Refresh if Cloudflare changes its ranges (https://www.cloudflare.com/ips/).
- Postgres 18 (apt) database `bebetter`. Secrets are in `/srv/bebetter/backend/.env` on the server only.

Auto-deploy: a push to `main` runs the GitHub Actions `deploy` job. It connects over SSH as `bebetter` with a key that can only run `bebetter-deploy backend` (or `frontend` for the frontend repo).
Manual deploy on the server: `sudo -u bebetter bebetter-deploy backend|frontend|all`.
