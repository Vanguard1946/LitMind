"""Build a single versioned card edit from targeted collaborative reading changes."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from .errors import Conflict
from .models import Edit, Personal, Point, ReadingPatch, Record


class NoteChange(Record):
    authorized: StrictBool = Field(
        description="仅用户明确要求写入综合精读笔记时为 true"
    )
    text: str = Field(min_length=1)
    mode: Literal["append", "replace"] = Field(
        default="append",
        description="默认只追加新段落。明确要求重写时才用 replace 传完整笔记",
    )

    @model_validator(mode="after")
    def require_permission(self):
        if not self.authorized:
            raise ValueError("未明确要求写入综合精读笔记")
        return self


class LocatedPoint(Point):
    location: str = Field(
        min_length=1, description="原文可复核位置，如章节、图号或 PDF 页"
    )


class PointChange(Record):
    indices: list[Annotated[int, Field(strict=True, ge=0)]] = Field(
        default_factory=list,
        description="最新 reading.points 的零基下标。空为新增，一个为修订，多个为合并重复项",
    )
    point: LocatedPoint


def append_once(current, addition):
    if not current or current == addition or current.endswith("\n\n" + addition):
        return current or addition
    return current + "\n\n" + addition


class CloseReading(Record):
    notes: NoteChange | None = None
    discussion: str | None = Field(
        default=None, min_length=1, description="仅追加本次值得保留的问答与结论"
    )
    points: list[PointChange] = Field(default_factory=list)

    def revised_points(self, original):
        # Resolve all indices against the same version, even when merging several rows.
        used = set()
        replacements = {}
        additions = []
        for change in self.points:
            indices = sorted(change.indices)
            for index in indices:
                if index in used or index >= len(original):
                    raise Conflict("知识点下标重复或越界，请核对最新 reading.points")
                used.add(index)
            point = change.point.model_dump()
            if indices:
                if "uses" not in change.point.model_fields_set:
                    point["uses"] = list(
                        dict.fromkeys(
                            use for i in indices for use in original[i]["uses"]
                        )
                    )
                replacements[indices[0]] = point
            else:
                additions.append(point)
        result = [
            replacements.get(i, old)
            for i, old in enumerate(original)
            if i not in used or i in replacements
        ]
        for point in additions:
            if point not in result:
                result.append(point)
        return result

    def to_edit(self, card, version):
        if version != card["version"]:
            raise Conflict("记录已更新，请重新读取并核对知识点下标和笔记")
        if not (self.notes or self.discussion or self.points):
            raise ValueError("请提供本次精读需要保存的内容")
        edit = Edit(version=version)
        if self.notes:
            text = self.notes.text
            if self.notes.mode == "append":
                text = append_once(card["personal"]["notes"], text)
            edit.personal = Personal(notes=text)
        if self.discussion:
            edit.discussion = append_once(card["discussion"], self.discussion)
        if self.points:
            if card["review_required"] or not card["local"]:
                raise Conflict("请先补齐原文并核对版本，再更新知识点")
            edit.reading = ReadingPatch(
                points=self.revised_points(card["reading"]["points"])
            )
            edit.replace_points = any(change.indices for change in self.points)
        return edit
