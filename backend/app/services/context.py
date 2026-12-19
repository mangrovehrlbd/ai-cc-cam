"""Who is performing an operation — used for RBAC decisions and audit logging."""

from dataclasses import dataclass, field

from app.models import ServiceClient, User
from app.models.enums import ActorType


@dataclass
class RequestContext:
    user: User | None = None
    service_client: ServiceClient | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    request_id: str | None = None
    permissions: set[str] = field(default_factory=set)

    @property
    def actor_type(self) -> ActorType:
        if self.user is not None:
            return ActorType.USER
        if self.service_client is not None:
            return ActorType.SERVICE
        return ActorType.SYSTEM

    @property
    def user_id(self):
        return self.user.id if self.user else None

    def has(self, permission: str) -> bool:
        return permission in self.permissions


SYSTEM_CONTEXT = RequestContext()
