"""CSRF, password policy, login alerts and the audit log."""

from app.security import password_problem
from conftest import deliver, login, transfer


# ---- CSRF ------------------------------------------------------------------------------------


def test_login_sets_a_readable_csrf_cookie(client):
    r = login(client)
    cookies = r.headers.get_list("set-cookie")
    csrf = next(c for c in cookies if c.startswith("pm_csrf="))
    assert "HttpOnly" not in csrf and "SameSite=strict" in csrf
    session = next(c for c in cookies if c.startswith("pm_session="))
    assert "HttpOnly" in session


def test_state_change_without_csrf_header_is_refused(client):
    login(client)
    del client.headers["X-CSRF-Token"]
    body = {"payerAddress": "0x" + "1" * 40, "amount": "10", "dueInDays": 7}
    r = client.post("/api/invoices", json=body)
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    assert r.headers["X-Frame-Options"] == "DENY"  # rejections still carry the security headers


def test_wrong_csrf_header_is_refused(client):
    login(client)
    client.headers["X-CSRF-Token"] = "guess"
    r = client.post("/api/auth/logout")
    assert r.status_code == 403
    assert client.get("/api/auth/me").status_code == 200  # the forged logout did nothing


def test_reads_and_webhooks_do_not_need_csrf(client):
    login(client)
    del client.headers["X-CSRF-Token"]
    assert client.get("/api/invoices").status_code == 200
    assert deliver(client, transfer(10**6)).status_code == 200  # signed by HMAC instead


def test_me_reissues_a_missing_csrf_cookie(client):
    login(client)
    client.cookies.delete("pm_csrf")
    r = client.get("/api/auth/me")
    assert any(c.startswith("pm_csrf=") for c in r.headers.get_list("set-cookie"))


# ---- Password policy -------------------------------------------------------------------------


def test_password_policy():
    email = "brian@paymatch.test"
    assert password_problem("short1", email)
    assert password_problem("password123", email) == "這個密碼太常見，請換一個"
    assert password_problem("aaaaaaaaaaaa", email)
    assert password_problem("brian-is-great-2026", email)
    assert password_problem("x" * 129, email)
    assert password_problem("correct horse battery", email) is None


def change(client, current, new):
    return client.post("/api/auth/password", json={"currentPassword": current, "newPassword": new})


def test_change_password_logs_out_other_devices(client, tmp_path):
    login(client)
    from fastapi.testclient import TestClient

    other = TestClient(client.app)
    login(other)
    assert change(client, "Demo1234!", "correct horse battery").status_code == 204
    assert client.get("/api/auth/me").status_code == 200  # this device stays signed in
    assert other.get("/api/auth/me").status_code == 401  # the other one is signed out
    r = other.post("/api/auth/login", json={"email": "demo@paymatch.test", "password": "Demo1234!"})
    assert r.status_code == 401
    login(other, password="correct horse battery")


def test_change_password_rejects_weak_or_wrong(client):
    login(client)
    r = change(client, "wrong-password", "correct horse battery")
    assert r.status_code == 400 and "currentPassword" in r.json()["error"]["fields"]
    r = change(client, "Demo1234!", "password123")
    assert r.status_code == 400 and r.json()["error"]["fields"]["newPassword"] == "這個密碼太常見，請換一個"


def test_change_password_is_throttled(client):
    login(client)
    codes = [change(client, "wrong-password", "correct horse battery").status_code for _ in range(6)]
    assert codes[:5] == [400] * 5 and codes[5] == 429


# ---- Login alerts ----------------------------------------------------------------------------


def test_failed_logins_are_reported_at_next_login(client):
    first = login(client).json()
    assert first["securityNotice"] is None
    for _ in range(5):
        client.post("/api/auth/login", json={"email": "demo@paymatch.test", "password": "nope"})
    client.app.state.login_limiter.reset("demo@paymatch.test|testclient")  # the 15 minutes pass
    notice = login(client).json()["securityNotice"]
    assert notice["failedAttempts"] == 5 and notice["locked"] is True
    assert notice["lastFailedIp"] == "testclient"
    assert login(client).json()["securityNotice"] is None  # reported once


# ---- Audit log -------------------------------------------------------------------------------


def actions(client):
    return [e["action"] for e in client.get("/api/audit").json()["entries"]]


def test_audit_log_records_security_events(client):
    client.post("/api/auth/login", json={"email": "demo@paymatch.test", "password": "nope"})
    login(client)
    client.post("/api/invoices", json={"payerAddress": "0x" + "1" * 40, "amount": "10", "dueInDays": 7})
    change(client, "Demo1234!", "correct horse battery")
    got = actions(client)
    assert got[:4] == ["password.changed", "invoice.created", "login.success", "login.failed"]


def test_audit_log_is_private_to_each_merchant(client):
    login(client)
    login(client, "other@paymatch.test", "Other1234!")
    got = client.get("/api/audit").json()["entries"]
    assert [e["action"] for e in got] == ["login.success"]


def test_rejected_webhooks_are_audited_without_the_body(client, caplog):
    with caplog.at_level("INFO", logger="paymatch.audit"):
        deliver(client, transfer(10**6), signature="sha256=" + "0" * 64)
    line = next(r.getMessage() for r in caplog.records if "webhook.rejected" in r.getMessage())
    assert '"detail": "mismatch"' in line and "0x" not in line
