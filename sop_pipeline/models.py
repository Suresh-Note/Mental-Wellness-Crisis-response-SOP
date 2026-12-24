from datetime import date
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, HttpUrl

class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class Rubric(Record):
    criteria: list[Annotated[str, Field(min_length=1)]] = Field(min_length=1)
    max_retries: int = Field(strict=True, ge=0, le=5)


class Source(Record):
    id: str = Field(min_length=1)
    authority: str = Field(min_length=1)
    title: str = Field(min_length=1)
    date: date
    jurisdiction: str = Field(min_length=1)
    url: HttpUrl
    status: Literal["active", "superseded"] = "active"
    valid_until: date | None = None
    conflicts_with: list[str] = Field(default_factory=list)

class Procedure(Record):
    role: str = Field(min_length=1)
    action: str = Field(min_length=1)


class Passage(Record):
    id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    locator: str = Field(min_length=1)
    excerpt: str = Field(min_length=1)
    procedure: Procedure | None = None

class Query(Record):
    query: str = Field(min_length=1)

class Draft(Record):
    citation: str | None

class Review(Record):
    supported: bool = Field(strict=True)
    reason: str = Field(min_length=1)
