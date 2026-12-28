"""Describe the list and object arguments of the editing tools, so a client shows their keys to its model.

These schemas only describe. Each tool still checks its items itself and names the one that is wrong.
"""
from typing import Annotated

from pydantic import WithJsonSchema

from .structure import _ALIGN, _BORDER_TYPES, _BORDER_WIDTHS

_TEXT, _WHOLE, _NUMBER, _SWITCH = ({"type": kind} for kind in ("string", "integer", "number", "boolean"))
_POINTS, _MARGIN = {"type": "number", "minimum": 4, "maximum": 72}, {"type": "number", "minimum": -100, "maximum": 100}


def _choice(*values: str) -> dict:
    return {"type": "string", "enum": list(values)}


def _list(item: dict) -> dict:
    return {"type": "array", "items": item}


def _shape(required: str = "", **keys: dict) -> dict:
    return {"type": "object", "properties": keys, "required": required.split(), "additionalProperties": False}


_BLOCK = _shape("text reference_para_index", text=_TEXT, reference_para_index={**_WHOLE, "description": "서식을 복사할 문단, -1은 대상 문단"},
                style=_shape(bold=_SWITCH, first_line_indent_mm=_MARGIN, left_margin_mm=_MARGIN, keep_with_next=_SWITCH, keep_lines=_SWITCH))

TextEdits = Annotated[list[dict], WithJsonSchema(_list(_shape("section para_index old_text new_text", section=_WHOLE, para_index=_WHOLE, old_text=_TEXT, new_text=_TEXT)))]
FileEdits = Annotated[list[dict], WithJsonSchema(_list(_shape("old_text new_text", old_text=_TEXT, new_text=_TEXT)))]
Blocks = Annotated[list[dict], WithJsonSchema(_list(_BLOCK))]
Replacements = Annotated[list[dict], WithJsonSchema(_list(_shape("para_index paragraphs", para_index=_WHOLE, paragraphs=_list(_BLOCK))))]
RowOperations = Annotated[list[dict], WithJsonSchema(_list(_shape("op rows", op=_choice("clone", "delete"), rows=_list(_WHOLE), after=_WHOLE, times=_WHOLE, clear_text=_SWITCH)))]
CellSpot = Annotated[dict, WithJsonSchema(_shape("table_index row col", table_index=_WHOLE, row=_WHOLE, col=_WHOLE))]
ParagraphTargets = Annotated[list[dict], WithJsonSchema(_list(_shape(
    "para_index text_prefix", para_index=_WHOLE, text_prefix=_TEXT, char=_shape(text_color=_TEXT, bold=_SWITCH, italic=_SWITCH, font_size_pt=_POINTS),
    para=_shape(align=_choice(*sorted(_ALIGN)), keep_with_next=_SWITCH, keep_lines=_SWITCH, break_inside_words=_SWITCH, first_line_indent_mm=_MARGIN, left_margin_mm=_MARGIN), page_break=_SWITCH, only_colors=_list(_TEXT))))]
Cells = Annotated[list[dict], WithJsonSchema(_list(_shape(row=_WHOLE, col=_WHOLE, all=_SWITCH)))]
Border = Annotated[dict, WithJsonSchema(_shape("type", type=_choice(*sorted(_BORDER_TYPES)), sides=_list(_choice("left", "right", "top", "bottom")), width=_choice(*_BORDER_WIDTHS), color=_TEXT))]
Waivers = Annotated[list[dict], WithJsonSchema(_list(_shape("rule target reason", rule=_TEXT, target=_TEXT, reason=_TEXT)))]
Deletions = Annotated[list[dict], WithJsonSchema(_list(_shape(
    "reason", reason=_TEXT, para_index=_WHOLE, old_text=_TEXT, text_only=_SWITCH, pictures=_SWITCH, table_index=_WHOLE, first_text=_TEXT, nested=_SWITCH)))]
Figures = Annotated[list[dict], WithJsonSchema(_list(_shape("marker path width_mm height_mm", marker=_TEXT, path=_TEXT, width_mm=_NUMBER, height_mm=_NUMBER)))]
Resizes = Annotated[list[dict], WithJsonSchema(_list(_shape("member width_mm", member=_TEXT, width_mm=_NUMBER)))]
AssetReplacements = Annotated[list[dict], WithJsonSchema(_list(_shape("member path expected_asset_sha256", member=_TEXT, path=_TEXT, expected_asset_sha256=_TEXT, reframe=_SWITCH)))]
Mode = Annotated[str, WithJsonSchema(_choice("real", "fictional"))]
SaveFormat = Annotated[str, WithJsonSchema(_choice("HWP", "HWPX", "PDF"))]
PrintMethod = Annotated[int, WithJsonSchema({"type": "integer", "enum": [0, 4]})]
PageBreak = Annotated[str, WithJsonSchema(_choice("CELL", "TABLE", "NONE"))]
Align = Annotated[str, WithJsonSchema(_choice(*sorted(_ALIGN)))]
FontSize = Annotated[float, WithJsonSchema(_POINTS)]
VertAlign = Annotated[str, WithJsonSchema(_choice("TOP", "CENTER", "BOTTOM"))]
