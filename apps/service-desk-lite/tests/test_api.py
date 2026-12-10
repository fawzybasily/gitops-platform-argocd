def test_health(client):
    assert client.get("/healthz").json()["status"] == "ok"
    assert client.get("/readyz").status_code == 200


def test_create_and_list_ticket(client):
    r = client.post("/api/tickets", json={"title": "Printer jam", "requester": "alice", "priority": "high"})
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "open" and body["priority"] == "high"

    tickets = client.get("/api/tickets").json()
    assert [t["title"] for t in tickets] == ["Printer jam"]


def test_ticket_validation(client):
    assert client.post("/api/tickets", json={"title": "x", "requester": "bob"}).status_code == 422
    assert client.post("/api/tickets", json={"title": "ok title", "requester": "bob", "priority": "urgent"}).status_code == 422


def test_update_ticket_status(client):
    tid = client.post("/api/tickets", json={"title": "VPN slow", "requester": "bob"}).json()["id"]
    assert client.patch(f"/api/tickets/{tid}", json={"status": "closed"}).json()["status"] == "closed"
    assert client.get("/api/tickets?status_filter=closed").json()[0]["id"] == tid
    assert client.patch("/api/tickets/9999", json={"status": "closed"}).status_code == 404


def test_services_seeded(client):
    names = [s["name"] for s in client.get("/api/services").json()]
    assert "email" in names and "vpn" in names


def test_service_update_requires_admin(client, admin):
    assert client.put("/api/services/email", json={"status": "outage"}).status_code == 401
    assert client.put("/api/services/email", json={"status": "outage"}, headers={"X-Admin-Token": "wrong"}).status_code == 401
    r = client.put("/api/services/email", json={"status": "outage"}, headers=admin)
    assert r.status_code == 200 and r.json()["status"] == "outage"
    assert client.put("/api/services/nope", json={"status": "outage"}, headers=admin).status_code == 404


def test_outage_banner(client, admin):
    assert client.get("/api/banner").json() == {"message": "", "active": False}
    msg = {"message": "E-mail outage at site-north, ETA 14:00", "active": True}
    assert client.put("/api/banner", json=msg).status_code == 401
    assert client.put("/api/banner", json=msg, headers=admin).status_code == 200
    assert client.get("/api/banner").json() == msg


def test_metrics_exposed(client):
    client.post("/api/tickets", json={"title": "New laptop", "requester": "alice"})
    text = client.get("/metrics/").text
    assert "servicedesk_tickets_created_total" in text
    assert "servicedesk_services_in_outage" in text
