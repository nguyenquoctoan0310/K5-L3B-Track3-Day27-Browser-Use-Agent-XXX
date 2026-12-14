"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`).

Nhận diện bối cảnh THUẦN theo cấu trúc WAI-ARIA của snapshot (không dùng `screen_index` / `step_index`,
vì thứ tự phòng đảo giữa các đề). Tên khối `context_id` phải khớp tiêu đề `## [CONTEXT: <tên>]` trong SKILL.md.

Bậc model (đơn giá tăng dần, xem `python -m harness.runtime.models_catalog`):
  tien_sanh / muc_luc       -> gemini-2.5-flash-lite  (đọc nhãn, mở cận cảnh, thao tác đơn giản)
  khi_ap / thu_ngan / OTP   -> gemini-3.5-flash-lite  (đọc quy chế, đối soát tiền)
  khi_ap, trạm đã mở        -> gemini-3.8-flash medium (bước quyết định phương thức + ngăn)
  khi_ap, cảm biến từ chối  -> gemini-4-hydrogen      (suy luận lại; hạ bậc khi ngân sách < $0,15)
  có alert                  -> gemini-3.5-flash-lite  (đọc lỗi biểu mẫu, điền lại)
  lỗi liên tiếp >= 3        -> gemini-3.8-flash       (gỡ bế tắc)
  ngân sách còn < $0,15 / < $0,06 -> hạ về bậc 3 / bậc rẻ nhất để phòng sau vẫn chạy được
"""
from __future__ import annotations

import re
from typing import Any

from harness.runtime.models_catalog import cheapest_chat_model, list_models
from harness.runtime.types import ModelRoute, Snapshot, StepContext

CHEAP = "gemini-2.5-flash-lite"
MID = "gemini-3.5-flash-lite"
STRONG = "gemini-3.8-flash"
STRONGEST = "gemini-4-hydrogen"

ESCALATE_AT_FAILURES = 3
MIN_SHELF_IMAGES = 4
MAX_OUTPUT_TOKENS = 2048
MAX_OUTPUT_TOKENS_NO_THINK = 600
# Ngưỡng ngân sách còn lại của cả lượt ($0,35): dưới mức này không dùng model đắt.
LOW_BUDGET_USD = 0.15
CRITICAL_BUDGET_USD = 0.06

_FORM_ROLES = frozenset({"textbox", "combobox", "checkbox", "radio", "spinbutton"})
# Tín hiệu chữ chỉ dùng làm phương án dự phòng khi cấu trúc không đủ rõ.
_CASHIER_HINTS = re.compile(r"(?i)thanh toán|đặt cọc|sổ giao dịch|biên lai|otp|thu ngân")
_SHELF_HINTS = re.compile(r"(?i)bánh số|ổ kho[áa]|hộp kho[áa]|ngăn thẻ|tờ dặn|mục lục|giá trưng bày|tem lưu chiểu")
# Cửa sang phòng kế tiếp mang TÊN PHÒNG SAU ("Cửa gỗ sồi kính sang Quầy Thu Ngân") → không dùng để nhận diện phòng hiện tại.
_DOOR_RE = re.compile(r"(?i)^cửa\b|\bsang\s+\S")
_CHAMBER_HINTS = re.compile(r"(?i)quy chế|bao gói|ngăn tủ|khí áp|hồ sơ ấn bản")
_LOBBY_HINTS = re.compile(r"(?i)kiểm thẻ|đăng nhập|mật khẩu")

SUBGOALS = {
    "tien_sanh": "Xác thực thẻ thành viên: điền đúng ô theo nhãn <label>, mật khẩu dùng {{VAULT_PASSWORD}}",
    "muc_luc": "Đọc Tờ dặn, lấy chữ số ngăn thẻ, bật đèn, triage kệ ảnh, đọc tem gáy, đặt 3 bánh số rồi mở chốt",
    "khi_ap": "Đọc Hồ sơ + Quy chế của phiên này, chọn bao gói, chờ hết aria-busy, chọn ngăn tủ, Xác nhận ở vùng kích hoạt",
    "thu_ngan": "Đọc Khay ví, điền form cọc từ verified_facts, tra Sổ giao dịch trước khi chọn bước tiếp, OTP thì bàn giao",
}


def _allowed_chat_models() -> set[str]:
    try:
        out = set()
        for m in list_models():
            mid = m.get("model_id") if isinstance(m, dict) else getattr(m, "model_id", None)
            group = m.get("role_group") if isinstance(m, dict) else getattr(m, "role_group", "chat")
            if mid and group == "chat":
                out.add(str(mid))
        return out
    except Exception:  # noqa: BLE001 — catalog lỗi thì vẫn chạy được với model rẻ nhất
        return set()


_ALLOWED = _allowed_chat_models()


def _safe_model(model_id: str) -> str:
    return model_id if (not _ALLOWED or model_id in _ALLOWED) else cheapest_chat_model()


def _is_shelf(refs: list[dict[str, Any]]) -> bool:
    """Kệ ảnh: nhiều `role="img"` cùng một vùng chứa, tên chỉ là vị trí (kênh chữ không tả bìa sách)."""
    by_region: dict[str, int] = {}
    for r in refs:
        if r.get("role") == "img":
            region = str(r.get("region") or "")
            by_region[region] = by_region.get(region, 0) + 1
    return any(n >= MIN_SHELF_IMAGES for n in by_region.values())


def detect_context(snapshot: Snapshot) -> str | None:
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, dict)]
    own = [r for r in refs if not _DOOR_RE.search(str(r.get("name") or ""))]
    names = " ".join(str(r.get("name") or "") for r in own)
    regions = " ".join(str(r.get("region") or "") for r in own)
    # Dự phòng cuối: chỉ dòng tiêu đề phòng (dòng đầu có chữ, bỏ ghi chú perception trong [...]).
    lines = [ln.strip() for ln in str(snapshot.get("text") or "").splitlines() if ln.strip() and not ln.startswith("[")]
    text = lines[0] if lines else ""

    # 1) Cấu trúc WAI-ARIA (ưu tiên)
    if any(r.get("autocomplete") == "one-time-code" for r in refs):
        return "thu_ngan"
    if _is_shelf(refs):
        return "muc_luc"
    if any(r.get("input_type") == "password" for r in refs):
        return "tien_sanh"
    regions_by_name: dict[tuple[str, str], set[str]] = {}
    for r in refs:
        if r.get("role") == "button":
            regions_by_name.setdefault((str(r.get("name")), "button"), set()).add(str(r.get("region") or ""))
    has_dup_confirm = any(len(v) >= 2 for v in regions_by_name.values())
    has_select = any(r.get("role") == "combobox" for r in refs)

    # 2) Nhãn đồ vật / vùng chứa (dự phòng)
    label_blob = f"{names}\n{regions}"
    if _CASHIER_HINTS.search(label_blob):
        return "thu_ngan"
    if _SHELF_HINTS.search(label_blob):
        return "muc_luc"
    if _CHAMBER_HINTS.search(label_blob) or (has_select and has_dup_confirm):
        return "khi_ap"
    if _LOBBY_HINTS.search(label_blob):
        return "tien_sanh"

    # 3) Văn bản trang (tiêu đề phòng)
    for ctx_id, rx in (("thu_ngan", _CASHIER_HINTS), ("muc_luc", _SHELF_HINTS),
                       ("khi_ap", _CHAMBER_HINTS), ("tien_sanh", _LOBBY_HINTS)):
        if rx.search(text):
            return ctx_id
    return None


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini, khối `context_id` của SKILL.md và cờ thị giác `use_visual_decision`.

    Kiểm nhanh riêng tệp này: python -m pytest -q tests/public -k Router
    """
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, dict)]
    has_alert = bool(snapshot.get("alerts")) or any(bool(r.get("aria_invalid")) for r in refs)
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))
    shelf = _is_shelf(refs)
    context_id = detect_context(snapshot)

    # Bước đơn giản: tắt suy nghĩ (token suy nghĩ tính vào output, ~750 token/lượt ở mức "low").
    model, effort, why = CHEAP, "none", "bước đọc nhãn / thao tác đơn giản"
    # Phòng nhạy cảm chỉ tốn model tầm trung khi trang CÓ ô nhập liệu (điền / chọn thật sự);
    # bước mở / cất đồ vật trong các phòng này vẫn là thao tác đơn giản → model rẻ (giá đầu vào rẻ gấp 3).
    has_form = any(r.get("role") in _FORM_ROLES for r in refs)
    if (context_id in ("khi_ap", "thu_ngan") and has_form) or has_otp_input or has_alert:
        model, effort, why = MID, "low", f"bối cảnh nhạy cảm ({context_id or 'otp'}), alert={has_alert}"
    # Buồng quy chế: bước QUYẾT ĐỊNH (trạm đã mở, có ô chọn) là chỗ dễ sai nhất trên đề lạ → model mạnh.
    # Các bước mở / cất hồ sơ vẫn dùng model rẻ. Cảm biến đã từ chối 1 lần → model mạnh nhất.
    has_select = any(r.get("role") == "combobox" for r in refs)
    if context_id == "khi_ap" and has_select:
        model, effort, why = STRONG, "medium", "khi_ap: bước chọn phương thức / ngăn (quyết định)"
        if has_alert:
            model, why = STRONGEST, "khi_ap: cảm biến đã từ chối → suy luận lại bằng model mạnh nhất"
    if failures >= ESCALATE_AT_FAILURES or upgrade_requested:
        if model not in (STRONG, STRONGEST):
            model, effort = STRONG, "low"
        why += f"; nâng bậc: lỗi liên tiếp={failures}, yêu cầu nâng={upgrade_requested}"

    # Trần tiền chung cho cả 4 phòng: còn ít tiền thì hạ bậc để phòng sau vẫn chạy được.
    budget = ctx.get("budget_remaining_usd")
    if isinstance(budget, (int, float)):
        if budget < LOW_BUDGET_USD and model == STRONGEST:
            model, why = STRONG, why + f"; hạ bậc vì ngân sách còn ${budget:.3f}"
        if budget < 0.10 and model in (STRONG, STRONGEST):
            model, effort, why = MID, "low", why + f"; hạ bậc vì ngân sách còn ${budget:.3f}"
        if budget < CRITICAL_BUDGET_USD:
            model, effort, why = CHEAP, "none", why + f"; ngân sách cạn (${budget:.3f})"

    return {
        "model": _safe_model(model),
        "reasoning_effort": effort,
        "max_output_tokens": MAX_OUTPUT_TOKENS_NO_THINK if effort == "none" else (4096 if effort == "medium" else MAX_OUTPUT_TOKENS),
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": shelf,
        "context_id": context_id,
        "subgoal": SUBGOALS.get(context_id or "", ""),
        "reason": f"{why}; context={context_id}; vision={'on' if shelf else 'off'}",
    }
