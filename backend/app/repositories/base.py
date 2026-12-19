"""Generic repository helpers built on SQLAlchemy 2.x select() — all queries are parameterised."""

import math
import uuid
from typing import Any, Generic, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.database.base import Base
from app.schemas.common import PageParams

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    model: type[ModelT]
    label: str = "Resource"

    def __init__(self, db: Session):
        self.db = db

    def get(self, obj_id: uuid.UUID | Any) -> ModelT | None:
        return self.db.get(self.model, obj_id)

    def get_or_404(self, obj_id: uuid.UUID | Any) -> ModelT:
        obj = self.get(obj_id)
        if obj is None:
            raise NotFoundError(f"{self.label} not found")
        return obj

    def add(self, obj: ModelT) -> ModelT:
        self.db.add(obj)
        self.db.flush()
        return obj

    def select(self) -> Select:
        return select(self.model)


def paginate(db: Session, stmt: Select, params: PageParams) -> tuple[list[Any], int, int]:
    """Return (items, total, pages) for a select statement."""
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = db.scalar(count_stmt) or 0
    items = list(db.scalars(stmt.offset(params.offset).limit(params.page_size)).unique())
    pages = math.ceil(total / params.page_size) if total else 0
    return items, total, pages


def escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
