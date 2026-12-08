from typing import Annotated

from fastapi import Query
from sqlalchemy import tuple_


class PageParams:
    def __init__(
        self,
        limit: Annotated[int | None, Query(ge=1, le=100)] = None,
        before: Annotated[str | None, Query(min_length=1, max_length=36)] = None,
    ):
        self.limit = limit
        self.before = before

    def apply(self, query, model):
        if self.before:
            cursor_date = (
                query.with_only_columns(model.created_at, maintain_column_froms=True)
                .where(model.id == self.before)
                .correlate(None)
                .scalar_subquery()
            )
            query = query.where(tuple_(model.created_at, model.id) < tuple_(cursor_date, self.before))
        return query.order_by(model.created_at.desc(), model.id.desc()).limit(self.limit)
