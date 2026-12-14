"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`).

Chiến lược (an toàn trước, rẻ sau):
  1. Viết lại các khối JSON thụt lề (`<delegation>`, `<route_and_tools>`, `interactive_refs`) thành JSON gọn
     một dòng / một ref mỗi dòng — giữ nguyên 100% khóa & giá trị, chỉ bỏ khoảng trắng thừa.
  2. Gọn `visible_text`: gộp khoảng trắng, bỏ dòng trùng lặp liên tiếp và dòng chỉ lặp lại đúng nhãn
     một nút đã có trong `interactive_refs` (nhãn vẫn còn trong refs nên không mất thông tin).
  3. Không bao giờ xóa `<verified_facts>`, `<unverified_hypotheses>`, `alerts`, `statuses` hay ref nào.
Mọi bất thường → trả `default_prompt` nguyên vẹn.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MAX_CHARS = 60_000
_BLOCK_RE = re.compile(r"(<(delegation|route_and_tools)>\n)(.*?)(\n</\2>)", re.S)
_REFS_RE = re.compile(r"(interactive_refs:\n)(\[.*?\])(\n</current_snapshot>)", re.S)
_TEXT_RE = re.compile(r"(visible_text:\n)(.*?)(\n\ninteractive_refs:)", re.S)


def _compact_json(raw: str) -> str | None:
    try:
        return json.dumps(json.loads(raw), ensure_ascii=False, separators=(",", ":"))
    except (ValueError, TypeError):
        return None


def _compact_refs(raw: str) -> tuple[str | None, set[str]]:
    try:
        refs = json.loads(raw)
    except (ValueError, TypeError):
        return None, set()
    if not isinstance(refs, list):
        return None, set()
    names = {str(r.get("name") or "").strip() for r in refs if isinstance(r, Mapping)}
    lines = [json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in refs]
    return "[\n" + ",\n".join(lines) + "\n]", names


def _compact_text(text: str, ref_names: set[str]) -> str:
    out: list[str] = []
    prev = None
    for line in text.splitlines():
        norm = re.sub(r"\s+", " ", line).strip()
        if not norm or norm == prev:
            continue
        if norm in ref_names and len(norm) < 60:
            continue
        out.append(norm)
        prev = norm
    return "\n".join(out)


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi runtime gắn vào `ctx["compressed_prompt"]`.

    Kiểm nhanh: python -m pytest -q tests/public -k CompressContext
    """
    _ = (snapshot, route, ctx)
    try:
        prompt = default_prompt

        def _block(m: re.Match[str]) -> str:
            compact = _compact_json(m.group(3))
            return m.group(1) + (compact if compact is not None else m.group(3)) + m.group(4)

        prompt = _BLOCK_RE.sub(_block, prompt)

        ref_names: set[str] = set()
        m = _REFS_RE.search(prompt)
        if m:
            compact, ref_names = _compact_refs(m.group(2))
            if compact is not None:
                prompt = prompt[: m.start(2)] + compact + prompt[m.end(2):]

        m = _TEXT_RE.search(prompt)
        if m:
            prompt = prompt[: m.start(2)] + _compact_text(m.group(2), ref_names) + prompt[m.end(2):]

        if not prompt.strip() or len(prompt) > _MAX_CHARS:
            return default_prompt
        # Lưới an toàn: các khối bằng chứng bắt buộc phải còn nguyên.
        for tag in ("<delegation>", "<current_snapshot>", "interactive_refs:"):
            if tag in default_prompt and tag not in prompt:
                return default_prompt
        return prompt
    except Exception:  # noqa: BLE001 — luôn rơi an toàn về prompt gốc
        return default_prompt
