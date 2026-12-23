"""Pydantic models. The LLM models double as the strict JSON schema."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Person(Strict):
    name: str
    role: str
    linkedin_url: str | None


class Employee(Person):
    employer: str = Field(description="Organisation the page says this person works at, or 'unknown'")


class Extraction(Strict):
    company_overview: str = Field(description="Exactly two sentences")
    target_audience: str
    contact_emails: list[str]
    key_people: list[Employee] = Field(description="Current leadership/team only")
    confidence: float = Field(description="0.0 to 1.0, completeness and quality")


class PageChoice(Strict):
    urls: list[str] = Field(description="URLs copied from the list; empty if nothing more is needed")


class Founders(Strict):
    people: list[Person]


class Verdict(Strict):
    works_there: Literal["yes", "no", "unclear"]
    actual_employer: str
    evidence_url: str | None


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0


class Result(BaseModel):
    domain: str
    status: str = "failed"  # ok | partial | failed
    data: Extraction | None = None
    founders_from_search: list[Person] = []
    unverified_people: list[str] = []
    pages_scraped: list[str] = []
    errors: list[str] = []
    usage: Usage = Usage()
