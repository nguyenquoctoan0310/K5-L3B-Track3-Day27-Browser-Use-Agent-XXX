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


_LOOP_WINDOW = 5
_LOOP_MAX_REPEAT = 2


def _recent_fingerprints(ctx: Mapping[str, Any]) -> list[str]:
    """Vân tay các thao tác gần nhất trong CÙNG phòng (dựa vào `tried_actions_log` do runtime ghi)."""
    memory = ctx.get("memory") or {}
    log = memory.get("tried_actions_log") if isinstance(memory, Mapping) else None
    if not isinstance(log, list) or not log:
        return []
    room = (log[-1] or {}).get("room") if isinstance(log[-1], Mapping) else None
    same_room = [e for e in log if isinstance(e, Mapping) and e.get("room") == room]
    return [str(e.get("fingerprint") or "") for e in same_room[-_LOOP_WINDOW:]]


def _action_fingerprint(action: Mapping[str, Any], snapshot: Snapshot) -> str:
    refs = snapshot.get("refs") or []
    ref_id = str(action.get("ref") or "").strip()
    item = next((r for r in refs if r.get("ref") == ref_id), None)
    if item is None:
        name = str(action.get("name") or "").strip()
        item = next((r for r in refs if name and r.get("name") == name), None)
    if item is None:
        return ""
    return str(item.get("fingerprint") or f'{item.get("role")}|{item.get("name")}|{item.get("region", "")}')


def _loop_problem(action: Mapping[str, Any], snapshot: Snapshot, recent: list[str]) -> str:
    if str(action.get("type") or "") != "click_ref" or not recent:
        return ""
    fp = _action_fingerprint(action, snapshot)
    if not fp:
        return ""
    n = recent.count(fp)
    if n < _LOOP_MAX_REPEAT:
        return ""
    name = fp.split("|")[1] if "|" in fp else fp
    return (
        f"Bạn đã bấm «{name}» {n} lần trong {len(recent)} bước gần nhất mà trang không tiến triển. "
        "KHÔNG lặp lại thao tác này. Đọc lại visible_text/verified_facts, rồi chọn bước khác giúp tiến tới "
        "mục tiêu phòng (điền biểu mẫu bằng giá trị đã đọc, mở đồ vật chưa xem, hoặc bấm nút tiếp theo)."
    )


def _memory_value(memory: Mapping[str, Any], key: str, compartment: str) -> str:
    """Giá trị `key` trong một ngăn bộ nhớ (`verified_facts` / `unverified_hypotheses`, dạng list hoặc dict)."""
    box = memory.get(compartment)
    entries = box.values() if isinstance(box, Mapping) else (box if isinstance(box, list) else [])
    for e in entries:
        if isinstance(e, Mapping) and e.get("key") == key:
            return str(e.get("value") or "")
    return ""


def _lock_problem(action: Mapping[str, Any], ctx: Mapping[str, Any]) -> str:
    """Chặn mở khóa đoán mò: tổ hợp phải khớp chữ số ngăn thẻ và mã tem đã đọc trong bộ nhớ."""
    if str(action.get("type") or "") != "set_lock_wheels":
        return ""
    code = re.sub(r"\D", "", str(action.get("code") or ""))
    if len(code) != 3:
        return "set_lock_wheels cần đúng 3 chữ số trong trường code."
    memory = ctx.get("memory") or {}
    if not isinstance(memory, Mapping):
        return ""
    digit = str(memory.get("drawer_digit") or _memory_value(memory, "drawer_digit", "verified_facts"))
    if not digit:
        return (
            "Chưa có chữ số đầu của tổ hợp trong verified_facts: mở đồ vật ngăn thẻ / ngăn kéo và bấm nút "
            "kéo / mở bên trong để đọc số. KHÔNG mở khóa khi chưa đủ dữ kiện (mở sai bị phạt)."
        )
    if code[0] != digit:
        return f"Chữ số đầu của tổ hợp phải là {digit} (đọc từ ngăn thẻ), không phải {code[0]}."
    stamp = (
        str(memory.get("selected_stamp") or "")
        or _memory_value(memory, "selected_stamp", "verified_facts")
        or _memory_value(memory, "selected_stamp_candidate", "unverified_hypotheses")
    )
    stamp_digits = re.sub(r"\D", "", stamp)
    if not stamp_digits:
        return (
            "Chưa đọc mã tem trên gáy ấn bản đúng: chọn ấn bản theo kết quả thị giác, đọc mã tem ở cận cảnh, "
            "rồi mới mở khóa."
        )
    if len(stamp_digits) >= 2 and code[1:] != stamp_digits[-2:]:
        return f"Hai chữ số sau của tổ hợp phải lấy từ mã tem {stamp} ({stamp_digits[-2:]}), không phải {code[1:]}."
    return ""


def _problem(action: dict[str, Any] | None, snapshot: Snapshot, vision_on: bool = False) -> str:
    """Trả mô tả lỗi (rỗng nếu hành động dùng được)."""
    if action is None:
        return "Đầu ra không phải JSON hợp lệ."
    atype = str(action.get("type") or "").strip()
    if atype not in _VALID_TYPES:
        return f"type {atype!r} không hợp lệ; chỉ dùng: {', '.join(sorted(_VALID_TYPES))}."
    if atype == "visual_triage_shelf":
        has_imgs = any(r.get("role") == "img" for r in (snapshot.get("refs") or []))
        if not (vision_on and has_imgs):
            return (
                "visual_triage_shelf CHỈ dùng khi trang đang hiện kệ nhiều ảnh (role=img) cần đọc bằng thị giác. "
                "Trang hiện tại không có kệ ảnh — hãy thao tác trực tiếp với interactive_refs."
            )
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

    recent = _recent_fingerprints(ctx)
    best: dict[str, Any] | None = None
    feedback = ""
    # Gần cạn tiền / lượt gọi: bớt gọi lại để phòng sau vẫn còn ngân sách.
    budget = ctx.get("budget_remaining_usd")
    max_calls = 2 if isinstance(budget, (int, float)) and budget < 0.10 else _MAX_CALLS
    for attempt in range(max_calls):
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
        problem = _problem(action, snapshot, bool(route.get("use_visual_decision")))
        if not problem and action is not None:
            problem = _lock_problem(action, ctx) or _loop_problem(action, snapshot, recent)
        if not problem:
            return action
        # Chỉ giữ làm phương án dự phòng các hành động không gây hại (không giữ visual_triage_shelf sai chỗ:
        # runtime sẽ đánh trượt cả phòng với VISION_FAILED; không giữ set_lock_wheels sai mã: mở khóa đoán mò).
        atype = str(action.get("type") or "") if action is not None else ""
        if action is not None and atype in _VALID_TYPES and atype not in ("visual_triage_shelf", "set_lock_wheels"):
            best = best or action
        feedback = problem

    return best if best is not None else {"type": "wait", "reason": "model trả đầu ra hỏng 3 lần — quan sát lại"}
