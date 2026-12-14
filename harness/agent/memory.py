"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`).

Hợp đồng khóa bộ nhớ dùng chung với `security_gate.py` / `browser_tools.py` / `router.py`:

  verified_facts (đều `status="verified_active"` trừ khi ghi khác):
    - "selected_stamp"   mã tem LC-xx, `durable`, CHỈ có sau khi có bằng chứng mở khóa đồng.
    - "wallet_receiver"  tài khoản nhận cọc chính thức (Khay ví), `durable`.
    - "deposit_amount"   mức cọc quy định, chỉ chữ số (vd. "200000"), `durable`.
    - "drawer_digit"     chữ số đầu của tổ hợp khóa (Ngăn thẻ), `durable`.
    - "note:<tên cận cảnh>"  văn bản chính thức của một tấm cận cảnh đã mở (Tờ dặn, Hồ sơ, Quy chế...), `durable`.
    - "form_state"       `ephemeral`; `status="needs_reverify"` khi trang báo lỗi / form dựng lại.
  unverified_hypotheses:
    - key "selected_stamp_candidate": mã tem đọc trên gáy sách khi ổ khóa CHƯA mở.
  Khóa phẳng (để runner / test đọc nhanh): "selected_stamp", "wallet_receiver", "deposit_amount",
    "_form_dirty" (bool), "_form_dirty_step" (bước bắt đầu bẩn — cổng an ninh so với tried_actions_log
    để biết đã điền lại sau bước này chưa).
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

# ---------------------------------------------------------------------------- mẫu nhận dạng (theo cấu trúc nhãn, không theo đề)
_STAMP_RE = re.compile(r"\bLC-\d{1,4}\b")
# Nút "Copy" dính liền sau giá trị trong Khay ví: "TK-THUVIEN-01Copy", "200.000 đCopy"
_COPY_SUFFIX_RE = re.compile(r"(?<=\S)Copy\b")
_RECEIVER_RE = re.compile(
    r"(?im)^[ \t]*tài khoản nhận cọc[^\n:]{0,60}:?[ \t]*(?:\n[ \t]*)?([A-Z0-9]+(?:-[A-Z0-9]+)+)\b"
)
_AMOUNT_RE = re.compile(
    r"(?im)^[ \t]*mức cọc[^\n\d:]{0,40}:?[ \t]*(?:\n[ \t]*)?(\d{1,3}(?:[.,]\d{3})+|\d+)"
)
_DRAWER_RE = re.compile(r"(?i)ngăn kệ số\s*:?\s*(\d)\b")
_HELD_STAMP_RE = re.compile(r"(?i)đang cầm\s*:?\s*(LC-\d{1,4})\b")

_LOCKED_PHRASES = ("đang khóa", "đang khoá")
_UNLOCK_PHRASES = (
    "đã mở khóa", "đã mở khoá", "mở khóa thành công", "mở khoá thành công", "đã mở thành công",
)
_SPINE_WORD = "gáy"          # mã tem in trên gáy sách — phân biệt với danh sách mã tem ở form thu ngân / Sổ
_SPINE_WINDOW = 80
_NOTE_MAX_CHARS = 1800  # quy chế / tờ dặn dài: cắt ngắn làm mất dòng ngoại lệ ở cuối
_FORM_ROLES = frozenset({"textbox", "combobox", "checkbox", "radio", "spinbutton"})


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _drop_unverified(memory: dict[str, Any], key: str) -> None:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, dict):
        uh.pop(key, None)
    elif isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    _drop_unverified(memory, key)
    entry = {
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    }
    uh = memory["unverified_hypotheses"]
    if isinstance(uh, dict):
        uh[key] = entry
    else:
        uh.append(entry)


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    entry = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }
    vf = memory["verified_facts"]
    if isinstance(vf, dict):
        vf[key] = entry
    else:
        vf[:] = [x for x in vf if not (isinstance(x, dict) and x.get("key") == key)]
        vf.append(entry)


def _fact_entries(memory: Mapping[str, Any]) -> list[dict[str, Any]]:
    vf = memory.get("verified_facts")
    if isinstance(vf, dict):
        return [v for v in vf.values() if isinstance(v, dict)]
    if isinstance(vf, list):
        return [v for v in vf if isinstance(v, dict)]
    return []


def _rooms_completed(memory: Mapping[str, Any]) -> int:
    prog = memory.get("progress_log")
    rooms = prog.get("rooms_completed") if isinstance(prog, Mapping) else None
    return len(rooms) if isinstance(rooms, list) else 0


# ---------------------------------------------------------------------------- 3.1 dữ kiện bền từ văn bản chính thức
def _distill_durable(memory: dict[str, Any], text: str, step: int) -> None:
    clean = _COPY_SUFFIX_RE.sub("", text)

    m = _RECEIVER_RE.search(clean)
    if m:
        receiver = m.group(1)
        _put_verified(memory, "wallet_receiver", receiver, durability="durable", channel="dom_text",
                      step=step, exact_text=receiver)
        memory["wallet_receiver"] = receiver

    m = _AMOUNT_RE.search(clean)
    if m:
        raw_amount = m.group(1)
        digits = re.sub(r"\D", "", raw_amount)
        if digits:
            _put_verified(memory, "deposit_amount", digits, durability="durable", channel="dom_text",
                          step=step, exact_text=raw_amount)
            memory["deposit_amount"] = digits

    m = _DRAWER_RE.search(clean)
    if m:
        _put_verified(memory, "drawer_digit", m.group(1), durability="durable", channel="dom_text",
                      step=step, exact_text=m.group(0))
        memory["drawer_digit"] = m.group(1)


def _distill_closeup_note(memory: dict[str, Any], snapshot: Snapshot, text: str, step: int) -> None:
    """Lưu văn bản chính thức của tấm cận cảnh đang mở (Tờ dặn, Hồ sơ, Quy chế...) để dùng ở các bước sau.

    Bỏ qua: cận cảnh có ô nhập (trạng thái động), ổ khóa bánh số (nhiễu), và cận cảnh có mã tem trên gáy
    (mã tem chỉ được nằm ở ngăn giả thuyết cho tới khi mở khóa).
    """
    refs = snapshot.get("refs") or []
    if any(str(a).strip() for a in (snapshot.get("alerts") or [])):
        return  # trang đang báo lỗi/sự cố → nội dung là trạng thái tạm, không phải tài liệu chính thức
    closers = [str(r.get("name") or "") for r in refs if str(r.get("name") or "").startswith("Cất lại:")]
    if len(closers) != 1:
        return
    if any(str(r.get("role") or "") in _FORM_ROLES for r in refs):
        return
    title = closers[0].split(":", 1)[1].strip()
    idx = text.rfind("Cất lại")
    if not title or idx < 0:
        return
    content = re.sub(r"\s+", " ", _COPY_SUFFIX_RE.sub("", text[idx + len("Cất lại"):])).strip()
    if not content or "▲" in content:
        return
    if _SPINE_WORD in content.casefold() and _STAMP_RE.search(content):
        return
    content = content[:_NOTE_MAX_CHARS]
    _put_verified(memory, f"note:{title}", content, durability="durable", channel="dom_text",
                  step=step, exact_text=content[:60])


# ---------------------------------------------------------------------------- 3.2 mã tem: giả thuyết → dữ kiện
def _spine_stamps(text: str) -> list[str]:
    """Mã tem nằm ngay sau chữ "gáy" (cận cảnh sách) — không lấy danh sách mã tem của form / Sổ giao dịch."""
    out = []
    low = text.casefold()
    for m in _STAMP_RE.finditer(text):
        if _SPINE_WORD in low[max(0, m.start() - _SPINE_WINDOW):m.start()]:
            out.append(m.group(0))
    return out


def _promote_stamp(memory: dict[str, Any], stamp: str, *, channel: str, step: int, exact_text: str = "") -> None:
    _put_verified(memory, "selected_stamp", stamp, durability="durable", channel=channel, step=step,
                  exact_text=exact_text)
    memory["selected_stamp"] = stamp
    _drop_unverified(memory, "selected_stamp_candidate")
    memory.pop("_stamp_candidate", None)


def _handle_stamp(memory: dict[str, Any], text: str, statuses: list[str], step: int) -> None:
    low_text = text.casefold()
    low_status = " ".join(statuses).casefold()
    locked = any(p in low_text for p in _LOCKED_PHRASES)
    rooms_done = _rooms_completed(memory)
    pending = memory.get("_stamp_candidate") if isinstance(memory.get("_stamp_candidate"), dict) else None

    # (a) Bằng chứng mở khóa trên trang: thông báo trạng thái (role="status") báo đã mở và trang không còn "đang khóa".
    unlocked_on_page = bool(statuses) and not locked and any(
        p in low_status or p in low_text for p in _UNLOCK_PHRASES
    )
    if unlocked_on_page:
        stamp = ""
        for s in statuses:
            m = _STAMP_RE.search(s)
            if m:
                stamp = m.group(0)
                break
        if not stamp:
            held = _HELD_STAMP_RE.search(text)
            anywhere = _STAMP_RE.search(text)
            stamp = held.group(1) if held else (anywhere.group(0) if anywhere else "")
        if not stamp and pending:
            stamp = str(pending.get("value") or "")
        if stamp:
            if stamp in text:
                _promote_stamp(memory, stamp, channel="dom_text", step=step, exact_text=stamp)
            else:
                _promote_stamp(memory, stamp, channel="dom_status", step=step)
            return

    # (b) Thấy mã tem trên gáy sách khi chưa mở khóa → chỉ là giả thuyết (sách xem sau cùng thắng).
    spine = _spine_stamps(text)
    if spine:
        stamp = spine[-1]
        _put_unverified(memory, "selected_stamp_candidate", stamp, step=step, exact_text=stamp)
        memory["_stamp_candidate"] = {"value": stamp, "rooms_done": rooms_done, "step": step}
        return

    # (c) Phòng kệ ảnh vừa được hạ tầng ghi nhận hoàn thành (rooms_completed tăng) sau khi thấy ứng viên:
    #     chỉ mở khóa đúng mới rời được phòng → ứng viên cuối cùng là mã tem thật.
    if pending and rooms_done > int(pending.get("rooms_done") or 0):
        _promote_stamp(memory, str(pending.get("value") or ""), channel="room_unlock", step=step)


# ---------------------------------------------------------------------------- 3.3 hạn dùng trạng thái biểu mẫu
_ROOM_LOCAL_KEYS = ("drawer_digit",)


def _is_room_local(key: Any) -> bool:
    k = str(key or "")
    return k.startswith("note:") or k in _ROOM_LOCAL_KEYS


def _drop_room_local(memory: dict[str, Any]) -> None:
    """Xóa ghi chú cận cảnh / chữ số ngăn thẻ của phòng đã qua (cả ở 2 ngăn), giữ nguyên dữ kiện xuyên phòng."""
    for name in ("verified_facts", "unverified_hypotheses"):
        box = memory.get(name)
        if isinstance(box, dict):
            for k in [k for k, v in box.items() if _is_room_local(k) or (isinstance(v, dict) and _is_room_local(v.get("key")))]:
                box.pop(k, None)
        elif isinstance(box, list):
            box[:] = [v for v in box if not (isinstance(v, dict) and _is_room_local(v.get("key")))]
    for k in _ROOM_LOCAL_KEYS:
        memory.pop(k, None)

def _handle_form_state(
    memory: dict[str, Any],
    refs: list[Any],
    alerts: list[str],
    events: dict[str, bool],
    step: int,
) -> None:
    rooms_done = _rooms_completed(memory)
    if rooms_done > int(memory.get("_rooms_seen") or 0):
        # Sang phòng mới: cờ lỗi biểu mẫu và ghi chú cục bộ của phòng cũ hết hiệu lực (giảm token prompt).
        memory["_rooms_seen"] = rooms_done
        memory["_form_dirty"] = False
        _drop_room_local(memory)

    form_refs = [r for r in refs if isinstance(r, Mapping) and str(r.get("role") or "") in _FORM_ROLES]
    invalid = any(bool(r.get("aria_invalid")) for r in form_refs)

    if events.get("form_rebuilt") or events.get("alert_appeared") or invalid:
        for entry in _fact_entries(memory):
            if entry.get("durability") == "ephemeral":
                entry["status"] = "needs_reverify"
        _put_verified(memory, "form_state", "needs_refill", durability="ephemeral", channel="page_events",
                      step=step, status="needs_reverify")
        if not memory.get("_form_dirty"):
            memory["_form_dirty_step"] = step
        memory["_form_dirty"] = True
        return

    if memory.get("_form_dirty") and form_refs and not alerts:
        # Form hiện tại sạch lỗi (không alert, không aria-invalid) → hết cờ bẩn.
        memory["_form_dirty"] = False
        _put_verified(memory, "form_state", "clean", durability="ephemeral", channel="page_events", step=step)


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt

    - Nhóm A: mã tem trên gáy sách → `unverified_hypotheses`; chỉ lên `verified_facts` khi trang báo đã mở khóa
      (role="status", không còn "đang khóa") hoặc hạ tầng ghi nhận phòng đã hoàn thành (`rooms_completed` tăng).
      Riêng `page_events.room_changed` KHÔNG đủ làm bằng chứng.
    - Nhóm D: `alert_appeared` / `form_rebuilt` / `aria-invalid` → mục `ephemeral` sang `needs_reverify`,
      bật `_form_dirty`; mọi mục `durable` giữ nguyên.
    """
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    refs = list(snapshot.get("refs") or [])
    alerts = [str(a) for a in (snapshot.get("alerts") or []) if str(a).strip()]
    statuses = [str(s) for s in (snapshot.get("statuses") or []) if str(s).strip()]
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    _distill_durable(memory, text, step)
    _handle_stamp(memory, text, statuses, step)
    _distill_closeup_note(memory, snapshot, text, step)
    _handle_form_state(memory, refs, alerts, events, step)
    return memory
