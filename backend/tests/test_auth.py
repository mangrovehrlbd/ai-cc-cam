from app.models import AuditLog
from app.models.enums import RoleName
from tests.conftest import PASSWORD, login, make_user


def test_login_me_and_permissions(client, db):
    make_user(db, "admin@test.io", RoleName.ADMIN)
    tokens = login(client, "admin@test.io")
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "ADMIN"
    assert "biometrics:manage" in body["permissions"]
    assert "hashed_password" not in body


def test_login_failure_is_generic_and_audited(client, db):
    make_user(db, "a@test.io", RoleName.ADMIN)
    r1 = client.post("/api/v1/auth/login", json={"email": "a@test.io", "password": "wrong"})
    r2 = client.post("/api/v1/auth/login", json={"email": "nobody@test.io", "password": "wrong"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["error"]["message"] == r2.json()["error"]["message"]
    assert db.query(AuditLog).filter_by(action="auth.login_failed").count() == 2


def test_inactive_user_cannot_login(client, db):
    u = make_user(db, "x@test.io", RoleName.SUPERVISOR)
    u.is_active = False
    db.commit()
    r = client.post("/api/v1/auth/login", json={"email": "x@test.io", "password": PASSWORD})
    assert r.status_code == 401


def test_refresh_rotation_and_reuse_detection(client, db):
    make_user(db, "a@test.io", RoleName.ADMIN)
    tokens = login(client, "a@test.io")
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200
    # the old refresh token is single use
    r2 = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r2.status_code == 401
    # access token cannot be used as refresh token
    r3 = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["access_token"]})
    assert r3.status_code == 401


def test_logout_revokes_tokens(client, db):
    make_user(db, "a@test.io", RoleName.ADMIN)
    tokens = login(client, "a@test.io")
    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert client.post("/api/v1/auth/logout", headers=h, json={"refresh_token": tokens["refresh_token"]}).status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401


def test_unauthenticated_and_invalid_token(client):
    assert client.get("/api/v1/employees").status_code == 401
    r = client.get("/api/v1/employees", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


def test_rbac_employee_role_is_restricted(client, db, employee):
    make_user(db, "emp@test.io", RoleName.EMPLOYEE, employee_id=employee.id)
    tokens = login(client, "emp@test.io")
    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    for path in ("/api/v1/employees", "/api/v1/cameras", "/api/v1/dashboard/summary", "/api/v1/users",
                 "/api/v1/reports/movement", "/api/v1/alerts"):
        r = client.get(path, headers=h)
        assert r.status_code == 403, path
        assert r.json()["error"]["code"] == "FORBIDDEN"


def test_supervisor_cannot_manage_users_or_biometrics(client, supervisor, employee):
    assert client.get("/api/v1/users", headers=supervisor).status_code == 403
    assert client.get(f"/api/v1/employees/{employee.id}/face-profiles", headers=supervisor).status_code == 403
    assert client.get("/api/v1/employees", headers=supervisor).status_code == 200


def test_login_rate_limited(client, db):
    make_user(db, "a@test.io", RoleName.ADMIN)
    codes = [client.post("/api/v1/auth/login", json={"email": "a@test.io", "password": "bad"}).status_code
             for _ in range(12)]
    assert 429 in codes


def test_password_policy_and_change(client, admin):
    weak = client.post("/api/v1/users", headers=admin, json={
        "email": "new@test.io", "full_name": "New", "password": "short", "role": "SUPERVISOR"})
    assert weak.status_code == 422
    r = client.post("/api/v1/auth/change-password", headers=admin,
                    json={"current_password": PASSWORD, "new_password": "An0ther!Strong"})
    assert r.status_code == 200
    login(client, "admin@test.io", "An0ther!Strong")


def test_user_admin_flow(client, admin, employee):
    r = client.post("/api/v1/users", headers=admin, json={
        "email": "Emp@Test.io", "full_name": "Emp", "password": "Str0ng!Passw0rd",
        "role": "EMPLOYEE", "employee_id": str(employee.id)})
    assert r.status_code == 201, r.text
    assert r.json()["email"] == "emp@test.io"
    # employee users must be linked
    r = client.post("/api/v1/users", headers=admin, json={
        "email": "x@test.io", "full_name": "X", "password": "Str0ng!Passw0rd", "role": "EMPLOYEE"})
    assert r.status_code == 422
    # duplicate link rejected
    r = client.post("/api/v1/users", headers=admin, json={
        "email": "y@test.io", "full_name": "Y", "password": "Str0ng!Passw0rd",
        "role": "EMPLOYEE", "employee_id": str(employee.id)})
    assert r.status_code == 409
    logs = client.get("/api/v1/audit-logs", headers=admin, params={"action": "user.create"}).json()
    assert logs["total"] == 1
