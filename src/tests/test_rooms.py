"""Front-desk room picker: floors 1-4 x 10 rooms, check-in by room, enrollment by reservation."""

from app import config
from tests.softkey import SoftKey


def rooms(client) -> dict:
    r = client.get("/api/checkin/rooms")
    assert r.status_code == 200, r.text
    return {x["room"]: x for x in r.json()["rooms"]}


def test_grid_has_four_floors_of_ten_rooms(client):
    grid = rooms(client)
    assert len(grid) == 40 and "101" in grid and "410" in grid and "411" not in grid and "501" not in grid
    assert grid["305"]["occupied"] is True        # seeded synthetic reservation RES-1002
    assert grid["101"]["occupied"] is False


def test_check_in_free_room_creates_reservation_once(client):
    r = client.post("/api/checkin/room", json={"room": "101", "nights": 3}).json()
    assert r["created"] is True and r["room"] == "101"
    again = client.post("/api/checkin/room", json={"room": "101"}).json()
    assert again["created"] is False and again["reservation_id"] == r["reservation_id"]
    assert rooms(client)["101"]["occupied"] is True


def test_unknown_rooms_are_refused(client):
    for room in ("411", "501", "100", "999"):
        assert client.post("/api/checkin/room", json={"room": room}).status_code == 404
    assert client.post("/api/checkin/room", json={"room": "1a1"}).status_code == 422


def test_enroll_by_reservation_then_guest_gets_key_for_that_room(client):
    rid = client.post("/api/checkin/room", json={"room": "207"}).json()["reservation_id"]
    o = client.post("/api/checkin/options", json={"reservation_id": rid}).json()
    key = SoftKey()
    v = client.post("/api/checkin/verify", json={"enrollment_id": o["enrollment_id"],
                                                 "credential": key.register(o["options"])})
    assert v.status_code == 200 and v.json()["room"] == "207"
    assert rooms(client)["207"]["passkeys"] == 1
    r = client.post("/api/message", json={"text": "My key card stopped working"}).json()
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": key.assertion(r["auth_options"])}).json()
    done = client.post("/api/actions/execute", json={"session_id": r["session_id"], "token": v["token"]}).json()
    assert done["result"]["room"] == "207"


def test_card_and_checkout_show_in_grid(client):
    rid = client.post("/api/checkin/room", json={"room": "402"}).json()["reservation_id"]
    assert client.post("/api/checkin/recovery", json={"reservation_id": rid, "pin": "4827"}).status_code == 200
    assert rooms(client)["402"]["recovery_card"] is True
    assert client.post("/api/checkout", json={"reservation_id": rid}).status_code == 200
    assert rooms(client)["402"]["occupied"] is False
    assert client.post("/api/checkin/options", json={"reservation_id": rid}).status_code == 404


def test_room_picker_is_staff_only(client, monkeypatch):
    monkeypatch.setattr(config, "STAFF_TOKEN", "s3cret")
    assert client.get("/api/checkin/rooms").status_code == 403
    assert client.post("/api/checkin/room", json={"room": "101"}).status_code == 403
    assert client.get("/api/checkin/rooms", headers={"X-Staff-Token": "s3cret"}).status_code == 200
