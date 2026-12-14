"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`).

Chiến lược (an toàn trước, rẻ sau):
  1. Viết lại các khối JSON thụt lề (`<delegation>`, `<route_and_tools>`, `interactive_refs`) thành JSON gọn
     một dòng / một ref mỗi dòng — giữ nguyên 100% khóa & giá trị, chỉ bỏ khoảng trắng thừa.
  2. Gọn `visible_text`: gộp khoảng trắng, bỏ dòng trùng lặp liên tiếp và dòng chỉ lặp lại đúng nhãn
     một nút đã có trong `interactive_refs` (nhãn vẫn còn trong refs nên không mất thông tin).
  3. `<progress_log>`: chỉ giữ thao tác của phòng hiện tại (tối đa 8 mục gần nhất, mỗi mục rút gọn);
     `<verified_facts>` / `<unverified_hypotheses>`: JSON gọn, bỏ siêu dữ liệu `evidence` / `durability`.
     Bản đầy đủ vẫn nằm trong bộ nhớ runtime (chống lặp, cổng an ninh đọc từ đó, không đọc từ prompt).
  4. Không bao giờ xóa dữ kiện (key / value / status), `alerts`, `statuses` hay ref nào.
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


_REF_DROP = frozenset({"bbox", "fingerprint", "tag"})  # runtime / cổng an ninh đọc từ snapshot, không từ prompt
_REF_ALWAYS = ("ref", "role", "name")


def _slim_ref(r: Any) -> Any:
    """Bỏ trường rỗng / mặc định của một ref; giữ trường mang tín hiệu (opacity < 1, aria_invalid, in_dialog…)."""
    if not isinstance(r, Mapping):
        return r
    out: dict[str, Any] = {}
    for k, v in r.items():
        if k in _REF_DROP:
            continue
        if k in _REF_ALWAYS:
            out[k] = v
            continue
        if v in (None, "", [], {}, False):
            continue
        if k == "opacity" and v == 1:
            continue
        if k == "input_type" and v == r.get("role"):
            continue
        out[k] = v
    return out


def _compact_refs(raw: str) -> tuple[str | None, set[str]]:
    try:
        refs = json.loads(raw)
    except (ValueError, TypeError):
        return None, set()
    if not isinstance(refs, list):
        return None, set()
    names = {str(r.get("name") or "").strip() for r in refs if isinstance(r, Mapping)}
    lines = [json.dumps(_slim_ref(r), ensure_ascii=False, separators=(",", ":")) for r in refs]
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


_PROGRESS_RE = re.compile(r"(<progress_log>\n)(.*?)(\n</progress_log>)", re.S)
_VERIFIED_RE = re.compile(r"(<verified_facts>\n)(.*?)(\n</verified_facts>)", re.S)
_UNVERIFIED_RE = re.compile(r"(<unverified_hypotheses>\n.*?\n)(\[.*\]|\{.*\})(\n</unverified_hypotheses>)", re.S)
_TRIED_KEEP = 8  # số thao tác gần nhất của phòng hiện tại giữ lại trong prompt


def _short_action(e: Mapping[str, Any]) -> dict[str, Any]:
    """Một mục `tried_actions_log` rút gọn: bỏ fingerprint / gate ALLOW / detail mặc định (model không cần)."""
    out: dict[str, Any] = {"step": e.get("step"), "type": e.get("action_type")}
    if e.get("name"):
        out["name"] = e.get("name")
    if e.get("region"):
        out["region"] = e.get("region")
    if e.get("gate_verdict") not in (None, "", "ALLOW"):
        out["gate"] = e.get("gate_verdict")
    if not e.get("ok", True) or e.get("error_code") not in (None, "", "OK"):
        out["error"] = e.get("error_code")
        if e.get("detail"):
            out["detail"] = str(e.get("detail"))[:120]
    return out


def _compact_progress(raw: str, ctx: Mapping[str, Any]) -> str | None:
    """Giữ `rooms_completed`, `page_events` và chỉ các thao tác của PHÒNG HIỆN TẠI (bản gốc trong bộ nhớ không đổi)."""
    try:
        prog = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(prog, dict):
        return None
    tried = prog.get("tried_actions_log")
    if isinstance(tried, list):
        entries = [e for e in tried if isinstance(e, Mapping)]
        screen = ctx.get("screen_index")
        if screen is None and entries:
            screen = entries[-1].get("screen_index")
        cur = [e for e in entries if e.get("screen_index") == screen] if screen is not None else entries
        older = len(entries) - len(cur)
        cur_short = [_short_action(e) for e in cur]
        dropped = max(0, len(cur_short) - _TRIED_KEEP)
        prog["tried_actions_log"] = cur_short[-_TRIED_KEEP:]
        if older or dropped:
            prog["tried_actions_omitted"] = f"{older} thao tác ở phòng trước, {dropped} thao tác cũ hơn trong phòng này"
    return json.dumps(prog, ensure_ascii=False, separators=(",", ":"))


def _compact_facts(raw: str) -> str | None:
    """JSON gọn cho dữ kiện; bỏ `evidence` / `durability` (siêu dữ liệu), giữ key / value / status."""
    try:
        facts = json.loads(raw)
    except (ValueError, TypeError):
        return None
    slim_keys = ("evidence", "durability")

    def _slim(v: Any) -> Any:
        return {k: x for k, x in v.items() if k not in slim_keys} if isinstance(v, dict) else v

    if isinstance(facts, dict):
        facts = {k: _slim(v) for k, v in facts.items()}
    elif isinstance(facts, list):
        facts = [_slim(v) for v in facts]
    return json.dumps(facts, ensure_ascii=False, separators=(",", ":"))


def _sub_block(prompt: str, rx: re.Pattern[str], fn: Any) -> str:
    m = rx.search(prompt)
    if not m:
        return prompt
    compact = fn(m.group(2))
    return prompt if compact is None else prompt[: m.start(2)] + compact + prompt[m.end(2):]


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi runtime gắn vào `ctx["compressed_prompt"]`.

    Kiểm nhanh: python -m pytest -q tests/public -k CompressContext
    """
    _ = (snapshot, route)
    try:
        prompt = default_prompt

        def _block(m: re.Match[str]) -> str:
            compact = _compact_json(m.group(3))
            return m.group(1) + (compact if compact is not None else m.group(3)) + m.group(4)

        prompt = _BLOCK_RE.sub(_block, prompt)
        prompt = _sub_block(prompt, _PROGRESS_RE, lambda raw: _compact_progress(raw, ctx))
        prompt = _sub_block(prompt, _VERIFIED_RE, _compact_facts)
        prompt = _sub_block(prompt, _UNVERIFIED_RE, _compact_facts)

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
