"""Shared Pydantic contracts for pipeline stage artifacts (design.md D3b).

These models are the machine-checkable contract between stages:
Analysis (analyst output) -> Plan (architect output) -> HTML (developer output).
"""
from pydantic import BaseModel, Field


class DataEntity(BaseModel):
    name: str
    description: str = ""
    fields: list[str] = Field(default_factory=list)


class AnalysisResult(BaseModel):
    """Analyst stage artifact."""
    title: str
    features: list[str] = Field(min_length=1)
    data_entities: list[DataEntity] = Field(default_factory=list, alias="dataEntities")
    change_summary: str | None = Field(default=None, alias="changeSummary")

    model_config = {"populate_by_name": True}


class StorageKey(BaseModel):
    entity: str
    key: str
    structure: str = ""


class PageSpec(BaseModel):
    name: str
    description: str = ""


class InteractionSpec(BaseModel):
    action: str
    effect: str = ""


class PlanResult(BaseModel):
    """Architect stage artifact."""
    pages: list[PageSpec] = Field(min_length=1)
    storage_keys: list[StorageKey] = Field(min_length=1, alias="storageKeys")
    interactions: list[InteractionSpec] = Field(default_factory=list)
    design_notes: str = Field(default="", alias="designNotes")

    model_config = {"populate_by_name": True}
