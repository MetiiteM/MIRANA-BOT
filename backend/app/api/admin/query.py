from typing import Annotated, Any, Literal

from fastapi import Depends, Path
from pydantic import BaseModel, Field
from sqlalchemy import Select, SQLColumnExpression, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import Base
from app.core.errors import NotFound
from app.core.money import MAX_RIAL
from app.schemas.admin import Page, Record

PathId = Annotated[int, Path(ge=1, le=MAX_RIAL)]


class Pagination(BaseModel):
    offset: Annotated[int, Field(ge=0, le=1_000_000)] = 0
    limit: Annotated[int, Field(ge=1, le=100)] = 25
    sort: Literal["newest", "oldest"] = "newest"


Slice = Annotated[Pagination, Depends()]


async def page[T, R: Record](
    db: AsyncSession,
    query: Select[T],
    order: SQLColumnExpression[Any],
    shape: type[R],
    options: Pagination,
) -> Page[R]:
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    ordered = order.desc() if options.sort == "newest" else order.asc()
    rows = await db.scalars(query.order_by(ordered).offset(options.offset).limit(options.limit))
    return Page(
        items=[shape.model_validate(row) for row in rows],
        total=total or 0,
        offset=options.offset,
        limit=options.limit,
    )


async def one[T: Base](db: AsyncSession, model: type[T], key: object, *, lock: bool = False) -> T:
    row = await db.get(model, key, with_for_update=lock)
    if row is None:
        raise NotFound("Record not found.")
    return row
