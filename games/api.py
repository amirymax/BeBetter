import uuid
from datetime import timedelta

from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from habits import goals
from habits.models import Habit, HabitLog
from habits.serializers import HabitSerializer
from habits.timezones import local_date, user_today, user_tz
from habits.views import _streak_map

from . import jigsaw
from ranking.api import _name
from ranking.models import RankingProfile

from .models import GAMES, LEVELS, PROGRESSION, GameRecord, GameSession

# Server-side check of a result (see GameSession)
SESSION_TTL = timedelta(hours=25)
RESUMABLE = {"sudoku", "jigsaw"}
PUZZLE_TTL = timedelta(days=30)
NETWORK_ALLOWANCE_MS = 3000  # the app's clock starts a moment after the server's, and the result arrives a moment later
COLORS_ROUND_MS = 45_000
MAX_OPEN_SESSIONS = 20
TOP = 50


def _better(game, a, b) -> bool:
    """True when score a beats score b."""
    lower, _, _ = GAMES[game]
    return a < b if lower else a > b


def _json(game, rec, today, level=""):
    lower = GAMES[game][0]
    base = {"game": game, "level": level or None, "lower_is_better": lower}
    if rec is None:
        return {**base, "best": None, "today_best": None, "last": None, "plays": 0}
    return {
        **base,
        "best": rec.best,
        "today_best": rec.today_best if rec.today_date == today else None,
        "last": rec.last,
        "plays": rec.plays,
    }


@api_view(["GET"])
def games(request):
    """
    GET → [{game, level, lower_is_better, best, today_best, last, plays}]: one entry per game,
    or per level for games with levels (sudoku: easy, medium, hard). Nulls before the first play.
    Progression games (jigsaw) are one summary entry: plays summed, bests per level come from their own endpoint.
    """
    today = user_today(request)
    rows = list(GameRecord.objects.filter(user=request.user))
    recs = {(r.game, r.level): r for r in rows}
    out = []
    for g in GAMES:
        if g in PROGRESSION:
            out.append({**_json(g, None, today), "plays": sum(r.plays for r in rows if r.game == g)})
        else:
            out.extend(_json(g, recs.get((g, lv)), today, lv) for lv in LEVELS.get(g, [""]))
    return Response(out)


def _jigsaw_solved(user) -> set[int]:
    return {int(lv) for lv in GameRecord.objects.filter(user=user, game="jigsaw").values_list("level", flat=True)}


@api_view(["GET"])
def jigsaw_levels(request):
    """
    GET → {total, solved, levels[{level, grid, image, thumb, author, source, unlocked, best, plays}]}.
    Level 1 is open; each solved level opens the next one.
    """
    recs = {int(r.level): r for r in GameRecord.objects.filter(user=request.user, game="jigsaw")}
    levels = []
    for n in range(1, jigsaw.level_count() + 1):
        r = recs.get(n)
        levels.append({**jigsaw.level_json(n), "unlocked": n == 1 or (n - 1) in recs,
                       "best": r.best if r else None, "plays": r.plays if r else 0})
    return Response({"total": len(levels), "solved": len(recs), "levels": levels})


def _level(request, game) -> str:
    """The request's level for this game, validated (jigsaw: must be unlocked)."""
    levels = LEVELS.get(game)
    level = request.data.get("level") or ""
    if levels:
        level = level or "medium"  # clients from before levels existed played medium
        if level not in levels:
            raise ValidationError({"level": [f"Must be one of: {', '.join(levels)}."]})
    elif game in PROGRESSION:
        try:
            n = int(level)
        except (TypeError, ValueError):
            n = 0
        if not 1 <= n <= jigsaw.level_count():
            raise ValidationError({"level": [f"Must be a level from 1 to {jigsaw.level_count()}."]})
        if n > 1 and (n - 1) not in _jigsaw_solved(request.user):
            raise ValidationError({"level": ["Solve the previous level first."]})
        level = str(n)
    elif level:
        raise ValidationError({"level": ["This game has no levels."]})
    return level


@api_view(["POST"])
def start(request, game):
    """POST {level?} when the round's clock starts → {session}. Send the session with the result to get on the game board."""
    if game not in GAMES:
        raise NotFound()
    level = _level(request, game)
    mine = GameSession.objects.filter(user=request.user)
    now = timezone.now()
    mine.exclude(game__in=RESUMABLE).filter(started_at__lt=now - SESSION_TTL).delete()
    mine.filter(game__in=RESUMABLE, started_at__lt=now - PUZZLE_TTL).delete()
    # Quick rounds must not evict a saved puzzle while its player is away.
    mine = mine.filter(game=game) if game in RESUMABLE else mine.exclude(game__in=RESUMABLE)
    keep = list(mine.order_by("-started_at").values_list("pk", flat=True)[:MAX_OPEN_SESSIONS - 1])
    mine.exclude(pk__in=keep).delete()
    session = GameSession.objects.create(user=request.user, game=game, level=level)
    return Response({"session": str(session.id)}, status=201)


def _ranked_score(request, game, level, score):
    """
    The result as the server can vouch for it, or None (no or unknown session: kept as a personal result only).
    Resumable puzzles use the app clock, which stops between visits.
    Quick timed games: never faster than the time since the session started, minus a small allowance for the network.
    Colours: only counts when the round really lasted its 45 seconds.
    """
    try:
        sid = uuid.UUID(str(request.data.get("session")))
    except ValueError:
        return None
    session = GameSession.objects.filter(pk=sid, user=request.user, game=game, level=level).first()
    if session is None:
        return None
    session.delete()
    elapsed = (timezone.now() - session.started_at).total_seconds() * 1000
    if game in RESUMABLE:
        # The server knows wall time only. Active play cannot exceed that interval.
        if elapsed > PUZZLE_TTL.total_seconds() * 1000 or score > elapsed + NETWORK_ALLOWANCE_MS:
            return None
        return score
    if elapsed > SESSION_TTL.total_seconds() * 1000:
        return None
    lower, _, hi = GAMES[game]
    if lower:
        ranked = max(score, round(elapsed) - NETWORK_ALLOWANCE_MS)
        return ranked if ranked <= hi else None
    return score if elapsed >= COLORS_ROUND_MS - NETWORK_ALLOWANCE_MS else None


@api_view(["POST"])
def play(request, game):
    """
    POST {score, level?, session?} (level required-ish for sudoku: easy|medium|hard, default medium)
    → the game's record, new_best / new_today_best flags, ranked (the checked result or null), new_ranked_best,
    and completed_habits (habits linked to the game, ticked now).
    """
    if game not in GAMES:
        raise NotFound()
    _, lo, hi = GAMES[game]
    score = request.data.get("score")
    if isinstance(score, bool) or not isinstance(score, int) or not lo <= score <= hi:
        raise ValidationError({"score": [f"Must be a whole number from {lo} to {hi}."]})
    level = _level(request, game)

    today = user_today(request)
    with transaction.atomic():
        ranked = _ranked_score(request, game, level, score)
        rec, created = GameRecord.objects.select_for_update().get_or_create(
            user=request.user, game=game, level=level,
            defaults={"best": score, "today_best": score, "today_date": today, "last": score})
        new_ranked = ranked is not None and (rec.ranked_best is None or _better(game, ranked, rec.ranked_best))
        if new_ranked:
            rec.ranked_best = ranked
        data = _save(game, rec, created, score, today, level)
        data["ranked"] = ranked
        data["new_ranked_best"] = new_ranked
        data["completed_habits"] = _tick_linked_habits(request, game, today)
    return Response(data)


def _rank(rows, key):
    """rows sorted best first → [(rank, row)]; rows with an equal key share a rank (1, 2, 2, 4)."""
    out, rank, prev = [], 0, object()
    for i, row in enumerate(rows, start=1):
        if key(row) != prev:
            rank, prev = i, key(row)
        out.append((rank, row))
    return out


@api_view(["GET"])
def ranking(request):
    """
    GET ?game=memory|numbers|colors|sudoku|jigsaw&level= (sudoku: easy|medium|hard, default medium)
    → {game, level, lower_is_better, top[{rank, name, username, score, levels, is_me}], me{rank, score, levels, visible}, participants}.
    Only people who joined the ranking (the same opt-in as the habit ranking) and only checked results (ranked_best).
    score: the best checked result (ms or points); jigsaw: levels = levels solved with a checked time, score = their total time
    (more levels first, then the shorter total). levels is null for the other games.
    """
    game = request.query_params.get("game", "")
    if game not in GAMES:
        raise ValidationError({"game": [f"Must be one of: {', '.join(GAMES)}."]})
    level = ""
    if game in LEVELS:
        level = request.query_params.get("level") or "medium"
        if level not in LEVELS[game]:
            raise ValidationError({"level": [f"Must be one of: {', '.join(LEVELS[game])}."]})
    lower = GAMES[game][0]
    me = request.user.pk
    visible_ids = set(RankingProfile.objects.filter(visible=True, user__is_active=True).values_list("user_id", flat=True))
    am_visible = me in visible_ids

    recs = GameRecord.objects.filter(game=game, ranked_best__isnull=False, user_id__in=visible_ids | {me})
    if game in PROGRESSION:
        agg = {}
        for uid, best in recs.values_list("user_id", "ranked_best"):
            n, total = agg.get(uid, (0, 0))
            agg[uid] = (n + 1, total + best)
        scores = {uid: {"levels": n, "score": total} for uid, (n, total) in agg.items()}
        order = lambda uid: (-scores[uid]["levels"], scores[uid]["score"])  # noqa: E731
    else:
        scores = {uid: {"levels": None, "score": best} for uid, best in recs.filter(level=level).values_list("user_id", "ranked_best")}
        order = lambda uid: scores[uid]["score"] if lower else -scores[uid]["score"]  # noqa: E731

    board = _rank(sorted((uid for uid in scores if uid in visible_ids), key=lambda uid: (order(uid), uid)), order)
    users = {u.pk: u for u in User.objects.filter(pk__in=[uid for _, uid in board[:TOP]])}
    mine = scores.get(me, {"levels": 0 if game in PROGRESSION else None, "score": None})
    return Response({
        "game": game,
        "level": level or None,
        "lower_is_better": lower,
        "top": [{"rank": r, "name": _name(users[uid]), "username": users[uid].username, **scores[uid], "is_me": uid == me}
                for r, uid in board[:TOP] if uid in users],
        "me": {"rank": next((r for r, uid in board if uid == me), None), **mine, "visible": am_visible},
        "participants": len(board),
    })


def _tick_linked_habits(request, game, today):
    """
    Finishing a round ticks today the user's active habits linked to this game
    (only where due today and not done yet). Returns what was ticked, for the app to celebrate.
    """
    tz = user_tz(request)
    done = []
    for habit in Habit.objects.filter(user=request.user, game=game, archived=False):
        if not habit.is_due(today) or local_date(habit.created_at, tz) > today:
            continue
        _, created = HabitLog.objects.get_or_create(habit=habit, date=today)
        if not created:
            continue
        habit = Habit.objects.prefetch_related("logs", "achievements").get(pk=habit.pk)
        streaks = _streak_map([habit], request)
        new_badge = goals.sync(habit, streaks[habit.id][0], today)
        habit = Habit.objects.prefetch_related("logs", "achievements").get(pk=habit.pk)
        done.append({
            "habit": HabitSerializer(habit, context={"request": request, "streaks": streaks}).data,
            "new_achievement": goals.badge_json(new_badge) if new_badge else None,
        })
    return done


def _save(game, rec, created, score, today, level=""):
    if created:
        new_best = new_today = True
    else:
        new_best = _better(game, score, rec.best)
        new_today = rec.today_date != today or _better(game, score, rec.today_best)
        if new_best:
            rec.best = score
        if new_today:
            rec.today_best, rec.today_date = score, today
        rec.last = score
    rec.plays += 1
    rec.save()
    return {**_json(game, rec, today, level), "new_best": new_best, "new_today_best": new_today}
