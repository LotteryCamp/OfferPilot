"""DOCX rendering for material versions."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from io import BytesIO
from typing import Any

from docx import Document

_UNSAFE_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def export_filename(material_type: str, version_no: int, is_draft: bool) -> str:
    safe_type = _UNSAFE_FILENAME.sub("-", material_type).strip(" .")[:80] or "材料"
    suffix = "-未定稿" if is_draft else ""
    return f"{safe_type}-v{version_no}{suffix}.docx"


def build_material_docx(
    *,
    material_type: str,
    version_no: int,
    status: str,
    blocks: Sequence[Mapping[str, Any]],
    missing_fact_keys: Sequence[str],
    stale_facts: Sequence[Mapping[str, Any]],
) -> bytes:
    document = Document()
    document.add_heading(material_type, level=1)
    state = "已定稿" if status == "final" else "未定稿"
    document.add_paragraph(f"v{version_no} · {state}")
    if status != "final":
        marker = document.add_paragraph()
        marker.add_run("未定稿").bold = True

    for block in blocks:
        title = block.get("title")
        if title:
            document.add_heading(str(title), level=2)
        text = str(block.get("text") or "")
        for line in text.split("\n"):
            document.add_paragraph(line)

    if missing_fact_keys:
        document.add_heading("待补事实", level=2)
        for fact_key in missing_fact_keys:
            document.add_paragraph(str(fact_key), style="List Bullet")

    if stale_facts:
        document.add_heading("依据事实已变化", level=2)
        for item in stale_facts:
            label = item.get("title") or item.get("fact_key") or "事实"
            change = item.get("change")
            detail = f"{label}（{change}）" if change else str(label)
            document.add_paragraph(detail, style="List Bullet")

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()
