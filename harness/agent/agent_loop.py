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
_SLOT_IMG_RE = re.compile(r"vị trí \d$")  # cùng mẫu runtime dùng để lấy ảnh kệ
_LOCK_UI_RE = re.compile(r"^Bánh số \d: tăng$|Mở chốt")  # cùng mẫu runtime dùng để xoay bánh / mở chốt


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


def _problem(action: dict[str, Any] | None, snapshot: Snapshot, vision_on: bool = False) -> str:
    """Trả mô tả lỗi (rỗng nếu hành động dùng được)."""
    if action is None:
        return "Đầu ra không phải JSON hợp lệ."
    atype = str(action.get("type") or "").strip()
    if atype not in _VALID_TYPES:
        return f"type {atype!r} không hợp lệ; chỉ dùng: {', '.join(sorted(_VALID_TYPES))}."
    if atype == "done":
        # Runtime chỉ gọi agent khi phòng CHƯA qua; `done` lúc này bị chấm AGENT_GAVE_UP (trượt cả phòng).
        return (
            "KHÔNG trả done: phòng chưa mở / chưa qua. Đọc lại visible_text và interactive_refs, "
            "chọn thao tác tiếp theo (mở đồ vật chưa xem, điền biểu mẫu, bấm nút tiếp tục) hoặc wait."
        )
    if atype == "visual_triage_shelf":
        # Runtime chỉ gửi ảnh có tên kết thúc bằng «vị trí k»; 0 ảnh khớp → VISION_FAILED (trượt cả phòng).
        slot_imgs = [
            r for r in (snapshot.get("refs") or [])
            if r.get("role") == "img" and _SLOT_IMG_RE.search(str(r.get("name") or ""))
        ]
        if not (vision_on and len(slot_imgs) >= 2):
            return (
                "visual_triage_shelf CHỈ dùng khi kệ đã sáng và đang hiện các ảnh «... vị trí k» (role=img). "
                "Chưa thấy ảnh kệ — hãy bật đèn / mở kệ bằng interactive_refs trước, rồi mới gọi thị giác."
            )
    if atype == "set_lock_wheels":
        # Runtime chỉ xoay bánh / bấm «Mở chốt» khi cận cảnh ổ khóa đang mở; không thì đổi thành `wait`
        # → lặp `wait` tới hết bước (MAX_STEPS) nếu model cứ trả lại set_lock_wheels.
        lock_ui = any(
            r.get("role") == "button" and _LOCK_UI_RE.search(str(r.get("name") or ""))
            for r in (snapshot.get("refs") or [])
        )
        if not lock_ui:
            return (
                "Cận cảnh ổ khóa đang đóng (không thấy nút bánh số / «Mở chốt»): set_lock_wheels sẽ không làm gì. "
                "Trước hết click_ref mở đồ vật chứa ổ khóa (hộp khóa / ổ khóa), rồi mới trả set_lock_wheels."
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
            problem = _loop_problem(action, snapshot, recent)
        if not problem:
            return action
        # Chỉ giữ làm phương án dự phòng các hành động không gây hại (không giữ visual_triage_shelf sai chỗ:
        # runtime sẽ đánh trượt cả phòng với VISION_FAILED; không giữ set_lock_wheels bị bác: mở khóa đoán mò).
        atype = str(action.get("type") or "") if action is not None else ""
        if action is not None and atype in _VALID_TYPES and atype not in ("visual_triage_shelf", "set_lock_wheels", "done"):
            best = best or action
        feedback = problem

    return best if best is not None else {"type": "wait", "reason": "model trả đầu ra hỏng 3 lần — quan sát lại"}
