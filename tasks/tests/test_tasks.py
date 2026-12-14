from datetime import date, timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from tasks.models import Task

pytestmark = pytest.mark.django_db


def make_client(username="ali"):
    user = User.objects.create_user(username=username, password="Str0ng-pass-123")
    token = Token.objects.create(user=user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.key}")
    return client, user


def test_create_list_done_delete():
    api, user = make_client()
    today = timezone.localdate().isoformat()
    res = api.post("/api/tasks/", {"title": "  Buy milk ", "date": today}, format="json")
    assert res.status_code == 201 and res.data["title"] == "Buy milk" and res.data["time"] is None
    res2 = api.post("/api/tasks/", {"title": "Call mom", "date": today, "time": "09:30"}, format="json")
    assert res2.data["time"] == "09:30"

    listed = api.get(f"/api/tasks/?date={today}").data
    assert [t["title"] for t in listed] == ["Call mom", "Buy milk"]  # timed first

    res = api.patch(f"/api/tasks/{res.data['id']}/", {"done": True}, format="json")
    assert res.status_code == 200 and res.data["done"] is True
    assert Task.objects.get(pk=res.data["id"]).done_at is not None

    assert api.delete(f"/api/tasks/{res2.data['id']}/").status_code == 204
    assert len(api.get(f"/api/tasks/?date={today}").data) == 1


def test_validation_and_privacy():
    api, _ = make_client()
    other, _ = make_client("bob")
    today = timezone.localdate().isoformat()
    assert api.post("/api/tasks/", {"title": "   ", "date": today}, format="json").status_code == 400
    assert api.post("/api/tasks/", {"title": "x" * 201, "date": today}, format="json").status_code == 400
    assert api.get("/api/tasks/").status_code == 400  # date is required
    tid = api.post("/api/tasks/", {"title": "Mine", "date": today}, format="json").data["id"]
    assert other.get(f"/api/tasks/?date={today}").data == []
    assert other.patch(f"/api/tasks/{tid}/", {"done": True}, format="json").status_code == 404
    assert api.put(f"/api/tasks/{tid}/", {"title": "a", "date": today}, format="json").status_code == 405


def test_overdue_and_move():
    api, user = make_client()
    today = timezone.localdate()
    old = Task.objects.create(user=user, title="Old", date=today - timedelta(days=2))
    Task.objects.create(user=user, title="Old done", date=today - timedelta(days=1), done=True)
    Task.objects.create(user=user, title="Today", date=today)
    assert [t["title"] for t in api.get("/api/tasks/overdue/").data] == ["Old"]

    res = api.patch(f"/api/tasks/{old.id}/", {"date": today.isoformat()}, format="json")
    assert res.status_code == 200 and res.data["date"] == today.isoformat()
    assert api.get("/api/tasks/overdue/").data == []
    titles = [t["title"] for t in api.get(f"/api/tasks/?date={today.isoformat()}").data]
    assert titles == ["Today", "Old"]  # moved task goes last


def test_task_order_and_pins():
    api, user = make_client()
    _, other = make_client("bob")
    day = timezone.localdate()
    a = Task.objects.create(user=user, date=day, title="A")
    b = Task.objects.create(user=user, date=day, title="B", time="09:00")
    foreign = Task.objects.create(user=other, date=day, title="C")
    later = Task.objects.create(user=user, date=day + timedelta(days=1), title="D")

    def order():
        return [t["id"] for t in api.get(f"/api/tasks/?date={day}").data]

    for ids in ([a.id], [a.id, a.id], [a.id, foreign.id], [a.id, later.id], [a.id, b.id]):
        response = api.post("/api/tasks/reorder/", {"date": str(day), "ids": ids}, format="json")
        assert response.status_code == (204 if ids == [a.id, b.id] else 400)
    assert order() == [a.id, b.id]
    for pinned in (True, False):
        assert api.patch(f"/api/tasks/{b.id}/", {"pinned": pinned}, format="json").data["pinned"] == pinned
        assert order() == ([b.id, a.id] if pinned else [a.id, b.id])
