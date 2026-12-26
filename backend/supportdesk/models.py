from typing import Literal

from pydantic import BaseModel, Field, field_validator


class Source(BaseModel):
    id: int
    title: str
    section: str
    text: str
    retrieval: Literal["keyword", "semantic", "both"] | None = None


class Ticket(BaseModel):
    ticket: str = Field(max_length=6000)

    @field_validator("ticket")
    @classmethod
    def validate_ticket(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Enter a customer message.")
        return value.strip()


class DraftWork(Ticket):
    status: Literal["draft_ready", "manual_review"]
    draft: str = Field(max_length=12000)
    reason: str = Field(default="", max_length=2000)
    sources: list[Source] = Field(max_length=5)


class SaveDraft(BaseModel):
    draft: str = Field(max_length=12000)
