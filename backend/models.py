import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    def dump(self):
        return self.model_dump_json()


class MetadataPatch(Record):
    title: str = Field(default="", min_length=1)
    title_zh: str = ""
    authors: str = ""
    year: str = Field("", pattern=r"^(\d{4})?$")
    source: str = ""
    kind: str = "期刊论文"
    issue: str = ""
    doi: str = ""
    discipline: str = ""
    keywords: list[str] = Field(default_factory=list, max_length=60)
    abstract: str = ""

    @field_validator("doi")
    @classmethod
    def normalize_doi(cls, v):
        v = (
            re.sub(
                r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", v, flags=re.IGNORECASE
            )
            .strip()
            .lower()
        )
        if v and not re.fullmatch(r"10\.\d{4,9}/\S+", v):
            raise ValueError("请输入完整 DOI 或 doi.org 链接")
        return v

    @field_validator("keywords")
    @classmethod
    def unique_keywords(cls, v):
        return list(dict.fromkeys(k for k in v if k))


class Metadata(MetadataPatch):
    title: str = Field(min_length=1)


class Point(Record):
    category: Literal[
        "理论与机制",
        "研究方法",
        "研究结论",
        "公式与模型",
        "数据与参数",
        "研究问题与局限",
    ]
    text: str = Field(min_length=1)
    uses: list[Literal["创新点", "候选引用", "方法借鉴"]] = Field(default_factory=list)
    location: str = "待核查"


class ReadingPatch(Record):
    status: Literal["未读全文", "部分阅读", "已全文粗读", "已深度研读"] = "未读全文"
    scope: str = ""
    grade: Literal["", "S", "A", "B", "C"] = ""
    reason: str = ""
    points: list[Point] = Field(default_factory=list)


class Reading(ReadingPatch):
    @model_validator(mode="after")
    def check_status(self):
        if self.grade and not self.reason:
            raise ValueError("请填写推荐理由")
        if self.status != "未读全文" and not self.scope:
            raise ValueError("请注明实际阅读范围和缺失内容")
        return self


class Personal(Record):
    status: Literal["未读", "阅读中", "已精读"] = "未读"
    notes: str = ""


class Collection(Record):
    favorite: bool = False
    cited: bool = False


class Card(Record):
    meta: Metadata
    reading: Reading = Field(default_factory=Reading)
    personal: Personal = Field(default_factory=Personal)
    collection: Collection = Field(default_factory=Collection)
    discussion: str = ""


class Reflection(Record):
    category: Literal["科学问题", "科研灵感"]
    text: str = Field(min_length=1)
    origin: str = "本人"
    progress: str = ""
    status: str
    papers: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def check_status(self):
        choices = (
            ["未解决", "部分解决", "已解决"]
            if self.category == "科学问题"
            else ["待探索", "已采纳", "暂时搁置"]
        )
        if self.status not in choices:
            raise ValueError("状态应为 " + " / ".join(choices))
        self.papers = list(dict.fromkeys(self.papers))
        return self


class Edit(Record):
    version: int = Field(ge=1)
    meta: MetadataPatch | None = None
    reading: ReadingPatch | None = None
    replace_points: bool = False
    confirm_review: bool = False
    personal: Personal | None = None
    collection: Collection | None = None
    discussion: str | None = None


class MergeRequest(Record):
    edit: Edit
    target: str = Field(pattern=r"^L[0-9]{6,12}$")
    target_version: int = Field(ge=1)
    confirmed: Literal[True]


class RestoreRequest(Record):
    version: int = Field(ge=1)
    snapshot: int = Field(ge=1)
    confirmed: Literal[True]


class AttributedReflection(Reflection):
    origin: str = Field(min_length=1)
