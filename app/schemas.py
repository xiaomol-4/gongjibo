"""请求/响应数据模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PatientIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    gender: Literal["男", "女", "未知"] = "未知"
    birth_date: str | None = None
    phone: str | None = None
    note: str | None = None


class FourDiagnosis(BaseModel):
    """四诊结构化录入。"""

    wang: str = Field(default="", description="望：神色形态、舌象")
    wen: str = Field(default="", description="闻：声息、气味")
    ask: str = Field(default="", description="问：寒热、汗、饮食、二便、睡眠")
    qie: str = Field(default="", description="切：脉象、按诊")


class EncounterIn(BaseModel):
    visit_at: str | None = None
    chief: str = Field(default="", description="主诉")
    four_dx: FourDiagnosis = FourDiagnosis()
    syndrome: str | None = Field(default=None, description="证型（由医师判定）")
    principle: str | None = Field(default=None, description="治法")
    note: str | None = None


class HerbItem(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    grams: float = Field(gt=0, le=500)


class PrescriptionIn(BaseModel):
    encounter_id: int
    formula_name: str | None = None
    herbs: list[HerbItem] = Field(min_length=1)
    dose_note: str | None = None
    pregnant: bool = False
    acknowledge_warnings: bool = False


class PrescriptionCheckIn(BaseModel):
    herbs: list[HerbItem] = Field(min_length=1)
    pregnant: bool = False


class AdviceIn(BaseModel):
    chief: str = ""
    four_dx: FourDiagnosis = FourDiagnosis()
    age: int | None = None
    gender: str | None = None


class AdviceOut(BaseModel):
    mode: Literal["llm", "rule"]
    candidates: list[dict] = []
    reasoning: str = ""
    disclaimer: str
