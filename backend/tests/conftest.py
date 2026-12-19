"""Test fixtures.

By default tests run against in-memory SQLite. Set TEST_DATABASE_URL to a PostgreSQL
database (it will be migrated with Alembic and truncated between tests) to run the
same suite against PostgreSQL.
"""

import os
import tempfile
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.fernet import Fernet

_TMP = Path(tempfile.mkdtemp(prefix="cctv-test-"))
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:")
os.environ["ENVIRONMENT"] = "test"
os.environ["ENABLE_BACKGROUND_JOBS"] = "false"
os.environ["MEDIA_DIR"] = str(_TMP / "media")
os.environ["EVIDENCE_DIR"] = str(_TMP / "media" / "evidence")
os.environ["TIMEZONE"] = "Asia/Dhaka"
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-that-is-long-enough-1234567890")
os.environ.setdefault("FIELD_ENCRYPTION_KEY", Fernet.generate_key().decode())
os.environ["LOG_LEVEL"] = "WARNING"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.permissions import DEFAULT_ROLE_PERMISSIONS, ROLE_DESCRIPTIONS  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.database.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Base,
    Camera,
    Employee,
    EmployeeFaceProfile,
    Role,
    User,
    Zone,
)
from app.models.enums import (  # noqa: E402
    CameraDirection,
    CameraType,
    FaceProfileStatus,
    RoleName,
    ZoneType,
)
from app.services import service_client_service  # noqa: E402
from app.services.context import SYSTEM_CONTEXT  # noqa: E402
from app.utils.time import local_tz, utcnow  # noqa: E402

PASSWORD = "Str0ng!Passw0rd"
IS_SQLITE = engine.dialect.name == "sqlite"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    if IS_SQLITE:
        Base.metadata.create_all(engine)
    else:
        from alembic import command
        from alembic.config import Config

        cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
        cfg.cmd_opts = type("o", (), {"x": [f"db_url={os.environ['DATABASE_URL']}"]})()
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
    yield


def _seed_roles(db) -> None:
    if db.query(Role).count():
        return
    for name, perms in DEFAULT_ROLE_PERMISSIONS.items():
        db.add(Role(name=str(name), description=ROLE_DESCRIPTIONS[name], permissions=list(perms), is_system=True))
    db.commit()


@pytest.fixture(autouse=True)
def _clean_db():
    limiter.reset()
    with engine.begin() as conn:
        if IS_SQLITE:
            conn.execute(text("PRAGMA foreign_keys=OFF"))
            for table in reversed(Base.metadata.sorted_tables):
                conn.execute(table.delete())
            conn.execute(text("PRAGMA foreign_keys=ON"))
        else:
            names = ", ".join(t.name for t in Base.metadata.sorted_tables)
            conn.execute(text(f"TRUNCATE {names} CASCADE"))
    db = SessionLocal()
    _seed_roles(db)
    db.close()
    yield


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------- users / auth


def make_user(db, email: str, role: RoleName, employee_id=None) -> User:
    role_obj = db.query(Role).filter_by(name=str(role)).one()
    user = User(email=email, full_name=email.split("@")[0], hashed_password=hash_password(PASSWORD),
                role=role_obj, employee_id=employee_id)
    db.add(user)
    db.commit()
    return user


def login(client, email: str, password: str = PASSWORD) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def auth_headers(client, email: str) -> dict:
    return {"Authorization": f"Bearer {login(client, email)['access_token']}"}


@pytest.fixture
def admin(db, client):
    make_user(db, "admin@test.io", RoleName.ADMIN)
    return auth_headers(client, "admin@test.io")


@pytest.fixture
def supervisor(db, client):
    make_user(db, "sup@test.io", RoleName.SUPERVISOR)
    return auth_headers(client, "sup@test.io")


@pytest.fixture
def api_key(db):
    _, key = service_client_service.create(db, SYSTEM_CONTEXT, f"ai-{uuid.uuid4().hex[:6]}")
    return {"X-API-Key": key}


# ---------------------------------------------------------------- domain factories


@pytest.fixture
def zones(db):
    data = {
        "gate": Zone(name="Main Gate", zone_type=ZoneType.MAIN_GATE),
        "work": Zone(name="Main Workspace", zone_type=ZoneType.MAIN_WORKSPACE),
        "break": Zone(name="Break Area", zone_type=ZoneType.BREAK_AREA, max_dwell_minutes=20),
        "server": Zone(name="Server Room", zone_type=ZoneType.CUSTOM, is_restricted=True),
    }
    db.add_all(data.values())
    db.commit()
    return data


@pytest.fixture
def camera(db, zones):
    cam = Camera(name="Gate Cam", camera_type=CameraType.WEBCAM, source_identifier="0",
                 zone_id=zones["gate"].id, direction=CameraDirection.BIDIRECTIONAL, is_test_device=True,
                 processing_config={})
    db.add(cam)
    db.commit()
    return cam


def make_employee(db, code: str, enrolled: bool = True, **kw) -> Employee:
    emp = Employee(employee_code=code, full_name=kw.pop("full_name", f"Employee {code}"), **kw)
    db.add(emp)
    db.flush()
    if enrolled:
        db.add(EmployeeFaceProfile(employee_id=emp.id, status=FaceProfileStatus.ENROLLED, consent_obtained=True,
                                   consent_recorded_at=utcnow(), reference_encrypted=None))
    db.commit()
    return emp


@pytest.fixture
def employee(db):
    return make_employee(db, "E-100", full_name="Test Employee")


def local_dt(y, m, d, hh, mm=0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=local_tz())


def today_at(hh, mm=0) -> datetime:
    now_local = utcnow().astimezone(local_tz())
    return now_local.replace(hour=hh, minute=mm, second=0, microsecond=0)


def minutes_ago(n: float) -> datetime:
    return utcnow() - timedelta(minutes=n)


def event_payload(camera, event_type: str, at: datetime, employee=None, **kw) -> dict:
    body = {
        "event_id": kw.pop("event_id", uuid.uuid4().hex),
        "camera_id": str(camera.id),
        "event_type": event_type,
        "timestamp": at.isoformat(),
        "confidence": kw.pop("confidence", 0.95),
    }
    if employee is not None:
        body["employee_id"] = str(employee.id if hasattr(employee, "id") else employee)
    for k, v in kw.items():
        body[k] = str(v) if isinstance(v, uuid.UUID) else v
    return body


def send(client, api_key, camera, event_type, at, employee=None, **kw) -> dict:
    r = client.post("/api/v1/internal/events", headers=api_key,
                    json=event_payload(camera, event_type, at, employee, **kw))
    assert r.status_code == 200, r.text
    return r.json()
