from fastapi import APIRouter

from app.api.v1.endpoints import (
    admin,
    alerts,
    auth,
    cameras,
    dashboard,
    employees,
    events,
    internal,
    movements,
    reports,
    submissions,
    users,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(employees.router)
api_router.include_router(cameras.router)
api_router.include_router(events.router)
api_router.include_router(movements.router)
api_router.include_router(submissions.router)
api_router.include_router(alerts.router)
api_router.include_router(reports.router)
api_router.include_router(dashboard.router)
api_router.include_router(admin.router)
api_router.include_router(internal.router)
