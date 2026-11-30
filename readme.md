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
