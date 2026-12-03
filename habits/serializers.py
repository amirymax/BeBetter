import re

from rest_framework import serializers

from . import goals
from .models import GAME_CHOICES, Habit
from django.utils.translation import gettext as _

HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


class HabitSerializer(serializers.ModelSerializer):
    current_streak = serializers.SerializerMethodField()
    best_streak = serializers.SerializerMethodField()
    goal_days = serializers.IntegerField(min_value=1, max_value=goals.MAX_GOAL, allow_null=True, required=False)
    goal_progress = serializers.SerializerMethodField()
    goal_reached = serializers.SerializerMethodField()
    next_goal = serializers.SerializerMethodField()
    badges = serializers.SerializerMethodField()
    game = serializers.ChoiceField(choices=GAME_CHOICES, allow_null=True, required=False)

    class Meta:
        model = Habit
        fields = [
            "id", "name", "emoji", "color", "schedule_type", "weekdays",
            "archived", "created_at", "current_streak", "best_streak",
            "goal_days", "goal_progress", "goal_reached", "next_goal", "badges", "game",
        ]
        read_only_fields = ["id", "created_at", "current_streak", "best_streak"]

    def _badge_days(self, habit):
        # Uses prefetched achievements when the view provides them.
        return sorted(a.goal_days for a in habit.achievements.all())

    def get_goal_progress(self, habit):
        return min(self.get_current_streak(habit), habit.goal_days) if habit.goal_days else None

    def get_goal_reached(self, habit):
        return bool(habit.goal_days) and habit.goal_days in self._badge_days(habit)

    def get_next_goal(self, habit):
        return goals.next_goal(habit.goal_days)

    def get_badges(self, habit):
        return [{"goal_days": d, "tier": goals.tier(d)} for d in self._badge_days(habit)]

    def _streaks(self, habit):
        # Views put precomputed streaks into context["streaks"] = {habit_id: (current, best)}.
        return self.context.get("streaks", {}).get(habit.id, (0, 0))

    def get_current_streak(self, habit):
        return self._streaks(habit)[0]

    def get_best_streak(self, habit):
        return self._streaks(habit)[1]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError(_("Name can't be empty."))
        return value

    def validate_color(self, value):
        if not HEX_COLOR.match(value):
            raise serializers.ValidationError(_("Use a hex color like #8BC34A."))
        return value.upper()

    def validate_weekdays(self, value):
        if not isinstance(value, list) or any(
            not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 6 for d in value
        ):
            raise serializers.ValidationError(_("Weekdays must be a list of numbers 0 (Mon) .. 6 (Sun)."))
        return sorted(set(value))

    def validate(self, attrs):
        schedule_type = attrs.get("schedule_type", getattr(self.instance, "schedule_type", Habit.SCHEDULE_DAILY))
        weekdays = attrs.get("weekdays", getattr(self.instance, "weekdays", []))
        if schedule_type == Habit.SCHEDULE_WEEKDAYS and not weekdays:
            raise serializers.ValidationError({"weekdays": [_("Pick at least one weekday.")]})
        if schedule_type == Habit.SCHEDULE_DAILY:
            attrs["weekdays"] = []
        return attrs


class LogSerializer(serializers.Serializer):
    done = serializers.BooleanField()
