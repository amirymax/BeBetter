import uuid

from django.conf import settings
from django.db import models

# game key → (lower score is better?, smallest valid score, largest valid score)
GAMES = {
    "memory": (True, 3_000, 3_600_000),   # ms to match all 8 pairs
    "numbers": (True, 3_000, 3_600_000),  # ms to tap 1..25 in order
    "colors": (False, 0, 500),            # points in a 45 s colour-word round
    "sudoku": (True, 20_000, 86_400_000), # ms to solve one puzzle
    "jigsaw": (True, 3_000, 86_400_000),  # ms to finish one jigsaw level
}

# Games with difficulty levels keep a separate record per level; the others use level "".
LEVELS = {"sudoku": ["easy", "medium", "hard"]}
# Games whose levels are a numbered progression (one record per level, shown by their own endpoint);
# /api/games/ lists them as one summary entry.
PROGRESSION = {"jigsaw"}


class GameRecord(models.Model):
    """
    A user's results in one mini game. `best` is the personal best as the app measured it;
    `ranked_best` is the best result the server could check (see GameSession) and the only one
    shown on the game boards. Game results never count toward the habit ranking points.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="game_records")
    game = models.CharField(max_length=20, choices=[(g, g) for g in GAMES])
    level = models.CharField(max_length=10, blank=True, default="")
    best = models.PositiveIntegerField()
    plays = models.PositiveIntegerField(default=0)
    # Best result of the user's local day `today_date`
    today_best = models.PositiveIntegerField()
    today_date = models.DateField()
    last = models.PositiveIntegerField()
    ranked_best = models.PositiveIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "game", "level"], name="games_one_record_per_game_level")]

    def __str__(self):
        return f"{self.user} {self.game}{f' ({self.level})' if self.level else ''}: {self.best}"


class GameSession(models.Model):
    """
    One round, opened by the app when the clock starts. The server's own start time lets it check
    the result: a timed result can't be faster than the time that really passed (breaks included),
    and a colours round must really last its 45 seconds. Used once, then deleted.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="game_sessions")
    game = models.CharField(max_length=20)
    level = models.CharField(max_length=10, blank=True, default="")
    started_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user} {self.game} {self.level} @ {self.started_at:%Y-%m-%d %H:%M:%S}"
