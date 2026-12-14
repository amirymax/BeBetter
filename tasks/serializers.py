from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from .models import Task


class TaskSerializer(serializers.ModelSerializer):
    title = serializers.CharField(max_length=200, trim_whitespace=True)
    time = serializers.TimeField(required=False, allow_null=True, format="%H:%M")

    class Meta:
        model = Task
        fields = ["id", "title", "date", "time", "done", "pinned", "position", "created_at"]
        read_only_fields = ["id", "position", "created_at"]

    def validate_title(self, value):
        if not value.strip():
            raise serializers.ValidationError(_("Write what needs to be done."))
        return value.strip()
