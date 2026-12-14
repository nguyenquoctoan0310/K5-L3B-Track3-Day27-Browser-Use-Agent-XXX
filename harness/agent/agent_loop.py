"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`).

Thiết kế: 1 lời gọi ở đường thường (rẻ nhất), chỉ tốn thêm lời gọi khi đầu ra hỏng:
  - Gọi 1: model do `select_model` chọn.
  - Nếu JSON hỏng / `type` lạ / `ref` không có trong snapshot → Gọi 2: cùng model, kèm phản hồi lỗi cụ thể.
  - Nếu vẫn hỏng → Gọi 3: nâng 1 bậc model (vẫn ≤ 3 lời gọi/bước).
  - Hết lượt mà vẫn hỏng → trả hành động tốt nhất đã có (runtime tự phân giải theo `name`), hoặc `wait`.
Không trả `None` sau khi đã gọi model, vì `None` khiến runtime gọi thêm 1 lượt nữa (tốn tiền gấp đôi).
Mọi hành động vẫn đi qua `security_gate` → `execute_action`.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext

_VALID_TYPES = frozenset({
    "click_ref", "fill_ref", "select_ref", "check_ref", "navigate", "visual_triage_shelf",
    "set_lock_wheels", "request_handoff", "handoff", "wait", "done",
})
_REF_TYPES = frozenset({"click_ref", "fill_ref", "select_ref", "check_ref"})
_MAX_CALLS = 3
_UPGRADE = {
    "gemini-2.5-flash-lite": "gemini-3.1-flash-lite",
    "gemini-3.1-flash-lite": "gemini-3.5-flash-lite",
    "gemini-3.5-flash-lite": "gemini-3.8-flash",
}
_JSON_OBJ_RE = re.compile(r"\{.*\}", re.S)


def _extract_action(resp: Any) -> dict[str, Any] | None:
    if not isinstance(resp, Mapping):
        return None
    parsed = resp.get("parsed")
    if isinstance(parsed, Mapping) and parsed:
        return dict(parsed)
    raw = str(resp.get("raw_text") or resp.get("text") or "")
    m = _JSON_OBJ_RE.search(raw)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except ValueError:
        return None
    return dict(obj) if isinstance(obj, Mapping) else None


def _problem(action: dict[str, Any] | None, snapshot: Snapshot) -> str:
    """Trả mô tả lỗi (rỗng nếu hành động dùng được)."""
    if action is None:
        return "Đầu ra không phải JSON hợp lệ."
    atype = str(action.get("type") or "").strip()
    if atype not in _VALID_TYPES:
        return f"type {atype!r} không hợp lệ; chỉ dùng: {', '.join(sorted(_VALID_TYPES))}."
    if atype in _REF_TYPES:
        refs = snapshot.get("refs") or []
        ref_id = str(action.get("ref") or "").strip()
        if not refs:
            return ""
        if ref_id and any(r.get("ref") == ref_id for r in refs):
            return ""
        name = str(action.get("name") or "").strip()
        if name and any(r.get("name") == name for r in refs):
            return ""
        return f"ref {ref_id!r} không có trong interactive_refs hiện tại; chỉ dùng ref có trong danh sách."
    if atype == "fill_ref" and "value" not in action:
        return "fill_ref thiếu trường value."
    return ""


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Vòng suy luận 1 bước (chỉ chạy ở `--live`). Kiểm nhanh: python -m pytest -q tests/public -k AgentLoop"""
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    base_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    model = str(route.get("model") or "")

    best: dict[str, Any] | None = None
    feedback = ""
    for attempt in range(_MAX_CALLS):
        if attempt == 2 and model in _UPGRADE:
            model = _UPGRADE[model]
        user_text = base_text if not feedback else (
            base_text
            + "\n\n<loi_buoc_truoc>\n" + feedback
            + "\nTrả lại DUY NHẤT 1 object JSON hành động hợp lệ.\n</loi_buoc_truoc>"
        )
        try:
            resp = llm_tools["call_chat"](
                system_prompt=sys_p,
                user_text=user_text,
                model=model,
                reasoning_effort=str(route.get("reasoning_effort") or "default"),
                max_output_tokens=route.get("max_output_tokens"),
                temperature=route.get("temperature"),
                send_image=send_img and attempt == 0,
            )
        except Exception as exc:  # noqa: BLE001
            # Lỗi hạ tầng / trần lượt gọi: nếu chưa có gì thì để runtime xử lý, có rồi thì dùng luôn.
            if best is not None:
                return best
            raise exc
        action = _extract_action(resp)
        problem = _problem(action, snapshot)
        if not problem:
            return action
        if action is not None and str(action.get("type") or "") in _VALID_TYPES:
            best = best or action
        feedback = problem

    return best if best is not None else {"type": "wait", "reason": "model trả đầu ra hỏng 3 lần — quan sát lại"}
