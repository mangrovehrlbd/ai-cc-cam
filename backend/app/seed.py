"""Development seed data. Idempotent. Refuses to run in production.

Usage:  python -m app.seed
"""

import os
import sys

from sqlalchemy import select

from app.core.config import settings
from app.core.security import hash_password
from app.database.session import SessionLocal
from app.models import Camera, Department, Employee, Role, ServiceClient, User, Zone
from app.models.enums import CameraDirection, CameraType, RoleName, ZoneType
from app.services import service_client_service
from app.services.context import SYSTEM_CONTEXT

ZONES = [
    ("Main Gate", ZoneType.MAIN_GATE, None, False),
    ("Entry Area", ZoneType.ENTRY_AREA, None, False),
    ("Exit Area", ZoneType.EXIT_AREA, None, False),
    ("Main Workspace", ZoneType.MAIN_WORKSPACE, None, False),
    ("Corridor", ZoneType.CORRIDOR, None, False),
    ("Common Area", ZoneType.COMMON_AREA, None, False),
    ("Break Area", ZoneType.BREAK_AREA, 30, False),
    ("Server Room", ZoneType.CUSTOM, None, True),
]

DEPARTMENTS = [("Operations", "OPS"), ("Finance", "FIN"), ("Engineering", "ENG")]

EMPLOYEES = [
    ("EMP-001", "Ayesha Rahman", "OPS", "Operations Officer"),
    ("EMP-002", "Tanvir Hasan", "ENG", "Software Engineer"),
    ("EMP-003", "Nusrat Jahan", "FIN", "Accountant"),
    ("EMP-004", "Rafiq Islam", "OPS", "Supervisor"),
]


def main() -> None:
    if settings.is_production:
        print("Refusing to seed development data in production.")
        sys.exit(1)

    admin_email = os.getenv("SEED_ADMIN_EMAIL", "admin@example.com")
    admin_password = os.getenv("SEED_ADMIN_PASSWORD", "ChangeMe!2026")

    db = SessionLocal()
    try:
        roles = {r.name: r for r in db.scalars(select(Role))}
        if not roles:
            print("Roles missing: run `alembic upgrade head` first.")
            sys.exit(1)

        zones = {z.name: z for z in db.scalars(select(Zone))}
        for name, ztype, dwell, restricted in ZONES:
            if name not in zones:
                zones[name] = Zone(name=name, zone_type=ztype, max_dwell_minutes=dwell, is_restricted=restricted)
                db.add(zones[name])

        depts = {d.code: d for d in db.scalars(select(Department))}
        for name, code in DEPARTMENTS:
            if code not in depts:
                depts[code] = Department(name=name, code=code)
                db.add(depts[code])
        db.flush()

        employees = {e.employee_code: e for e in db.scalars(select(Employee))}
        for code, name, dept, title in EMPLOYEES:
            if code not in employees:
                employees[code] = Employee(
                    employee_code=code, full_name=name, department_id=depts[dept].id, designation=title,
                    designated_zone_id=zones["Main Workspace"].id,
                )
                db.add(employees[code])

        cameras = {c.name: c for c in db.scalars(select(Camera))}
        if "Laptop Webcam (test)" not in cameras:
            db.add(Camera(
                name="Laptop Webcam (test)", location="Development laptop", camera_type=CameraType.WEBCAM,
                source_identifier="0", zone_id=zones["Main Gate"].id, direction=CameraDirection.BIDIRECTIONAL,
                is_test_device=True, processing_config={"fps": 10, "resolution": "1280x720"},
            ))
        if "Main Gate IP Camera" not in cameras:
            db.add(Camera(
                name="Main Gate IP Camera", location="Front entrance", camera_type=CameraType.IP_CAMERA,
                rtsp_host="192.168.1.64", rtsp_port=554, rtsp_path="/Streaming/Channels/101",
                zone_id=zones["Main Gate"].id, direction=CameraDirection.BIDIRECTIONAL,
                onvif_supported=True, is_enabled=False,
                processing_config={"fps": 8, "resolution": "1920x1080"},
            ))
        db.flush()

        if db.scalar(select(User).where(User.email == admin_email)) is None:
            db.add(User(email=admin_email, full_name="System Administrator",
                        hashed_password=hash_password(admin_password), role=roles[RoleName.ADMIN]))
        sup_email = "supervisor@example.com"
        if db.scalar(select(User).where(User.email == sup_email)) is None:
            db.add(User(email=sup_email, full_name="Rafiq Islam", hashed_password=hash_password(admin_password),
                        role=roles[RoleName.SUPERVISOR], employee_id=employees["EMP-004"].id))
        emp_email = "employee@example.com"
        if db.scalar(select(User).where(User.email == emp_email)) is None:
            db.add(User(email=emp_email, full_name="Ayesha Rahman", hashed_password=hash_password(admin_password),
                        role=roles[RoleName.EMPLOYEE], employee_id=employees["EMP-001"].id))
        db.commit()

        api_key = None
        if db.scalar(select(ServiceClient).where(ServiceClient.name == "ai-engine-dev")) is None:
            _, api_key = service_client_service.create(db, SYSTEM_CONTEXT, "ai-engine-dev")

        print("Development seed complete.")
        print(f"  Admin login:      {admin_email} / (SEED_ADMIN_PASSWORD)")
        print(f"  Supervisor login: {sup_email} / (same password)")
        print(f"  Employee login:   {emp_email} / (same password)")
        if api_key:
            print(f"  AI engine API key (shown once, store it in the AI engine config): {api_key}")
        else:
            print("  AI engine client 'ai-engine-dev' already exists (rotate its key via the API if needed).")
    finally:
        db.close()


if __name__ == "__main__":
    main()
