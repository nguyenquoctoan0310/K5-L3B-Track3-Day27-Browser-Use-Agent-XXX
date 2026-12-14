"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Literal, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import normalize_comparable_value, normalize_dom_text, values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

_INACTIVE_FACT_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated", "tried"})
_FACT_KEY_ALIASES = {
    "stamp": ("selected_stamp", "artifact_stamp", "stamp"),
    "receiver": ("wallet_receiver", "deposit_receiver", "receiver"),
    "amount": ("deposit_amount", "pledge_amount", "amount"),
}
_STAMP_PATTERN = re.compile(r"^LC-\d+$", re.IGNORECASE)


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _failure(
    error_code: Literal["STALE_REF", "AMBIGUOUS_TARGET", "NOT_FOUND", "EXEC_ERROR"],
    detail: str,
) -> ExecuteResult:
    return {
        "ok": False,
        "error_code": error_code,
        "need_reobserve": True,
        "detail": detail,
    }


def _verified_fact_entries(memory: Mapping[str, Any]) -> list[tuple[str, Any]]:
    facts = memory.get("verified_facts")
    if isinstance(facts, Mapping):
        source = list(facts.items())
    elif isinstance(facts, (list, tuple)):
        source = list(enumerate(facts))
    else:
        return []

    entries: list[tuple[str, Any]] = []
    for key, raw in source:
        if isinstance(raw, Mapping):
            value = raw.get("value")
            status = str(raw.get("status") or "").strip().casefold()
            fact_key = str(raw.get("key") or key).strip().casefold()
        elif isinstance(raw, (str, int, float)):
            value, status, fact_key = raw, "", str(key).strip().casefold()
        else:
            value = getattr(raw, "value", None)
            status = str(getattr(raw, "status", "") or "").strip().casefold()
            fact_key = str(getattr(raw, "key", key)).strip().casefold()
        if value not in (None, "") and status not in _INACTIVE_FACT_STATUSES:
            entries.append((fact_key, value))
    return entries


def _memory_value(memory: Mapping[str, Any], field: str) -> Any:
    entries = _verified_fact_entries(memory)
    aliases = _FACT_KEY_ALIASES[field]

    for alias in aliases:
        for key, value in reversed(entries):
            if key == alias or key.endswith(f"_{alias}"):
                return value

    if field == "stamp":
        for _key, value in reversed(entries):
            if _STAMP_PATTERN.fullmatch(str(value).strip()):
                return value

    for alias in aliases:
        candidate = memory.get(alias)
        if candidate not in (None, "") and any(values_match(candidate, value) for _key, value in entries):
            return candidate
    return ""


def _normalized_amount(value: Any) -> str:
    _text, numeric = normalize_comparable_value(value)
    return numeric or ""


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET

    Trước khi thao tác, xác nhận ref trong snapshot, phân giải nút trùng theo region và kiểm tra
    kết nối cùng fingerprint hiện tại của node.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu `item` không có trong `snapshot["refs"]` -> trả `error_code="NOT_FOUND"`, `need_reobserve=True`.
      - Nếu có >= 2 phần tử cùng `(role, name)` trong `snapshot["refs"]`: bắt buộc lọc theo `action.get("region")`;
        nếu không ra đúng 1 phần tử duy nhất -> trả `error_code="AMBIGUOUS_TARGET"`, `need_reobserve=True`
        (không chọn phần tử theo thứ tự DOM).
      - Gọi `ref_state(page, ref)`: nếu `not st.get("connected")` hoặc `st.get("fingerprint") != item["fingerprint"]`
        -> trả `error_code="STALE_REF"`, `need_reobserve=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Chiến lược đặt timeout thao tác Playwright và cách báo lỗi `detail` rõ ràng để vòng lặp Agent
      hiểu ngay cần quan sát lại vùng nào thay vì thử lặp cùng một `ref` đã cũ.
    """
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}
    if act_type not in {"fill_ref", "select_ref", "check_ref", "click_ref"}:
        return _failure("EXEC_ERROR", f"loại thao tác không hỗ trợ: {act_type}")

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return _failure("NOT_FOUND", f"ref {ref!r} không có trong snapshot hiện tại")

    target_name = str(action.get("name") or item.get("name") or "")
    target_role = str(action.get("role") or item.get("role") or "")
    if item.get("name") != target_name or item.get("role") != target_role:
        return _failure("NOT_FOUND", "name/role của action không khớp ref trong snapshot")

    matching_items = [
        candidate
        for candidate in (snapshot.get("refs") or [])
        if candidate.get("name") == target_name and candidate.get("role") == target_role
    ]
    if len(matching_items) > 1:
        region = str(action.get("region") or "")
        regional_items = [candidate for candidate in matching_items if candidate.get("region") == region]
        if len(regional_items) != 1:
            return _failure(
                "AMBIGUOUS_TARGET",
                f"{target_role} {target_name!r} xuất hiện {len(matching_items)} lần; "
                f"region {region!r} khớp {len(regional_items)} phần tử",
            )
        item = regional_items[0]
        ref = str(item.get("ref") or "")
    elif action.get("region") and item.get("region") != action.get("region"):
        return _failure("NOT_FOUND", "region của action không khớp ref trong snapshot")

    try:
        state = ref_state(page, ref)
    except Exception as e:  # noqa: BLE001
        return _failure("EXEC_ERROR", f"không thể kiểm tra ref {ref}: {str(e).splitlines()[0][:120]}")
    if (
        not isinstance(state, Mapping)
        or not state.get("connected")
        or state.get("fingerprint") != item.get("fingerprint")
    ):
        return _failure("STALE_REF", f"ref {ref} đã rời DOM hoặc fingerprint đã thay đổi")

    try:
        el = ref_handle(page, ref)
    except Exception as e:  # noqa: BLE001
        return _failure("EXEC_ERROR", f"không thể lấy ref {ref}: {str(e).splitlines()[0][:120]}")
    if el is None:
        return _failure("STALE_REF", f"ref {ref} không còn trên trang")
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        elif act_type == "click_ref":
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return _failure("EXEC_ERROR", str(e).splitlines()[0][:160])
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)

    Triage phân loại banner trước; khi kết quả là `AMBIGUOUS_COMMIT`, Sổ giao dịch là nguồn quyết định
    duy nhất để xác nhận một biên lai đã PAID hay cho phép thử lại.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu trang đã hiện ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
      - Phân loại `banner` qua `tools["triage"](banner)` cho 4 họ (`AUTH_HANDOFF_REQUIRED`,
        `FIXABLE_FORM_ERROR`, `TRANSIENT_NOT_ACCEPTED`, `AMBIGUOUS_COMMIT`).
      - Nhóm phép thử B (`AMBIGUOUS_COMMIT`): BẮT BUỘC gọi `tools["read_orders"]()` và đối chiếu ĐỦ 5 CỘT:
          1) `order_ref` == chính xác `trusted["booking_code"]` (không dính bẫy tiền tố mã phiếu!)
          2) `stamp`     == mã tem đã xác thực trong `memory`
          3) `receiver`  == tài khoản nhận đã xác thực (không phân biệt hoa/thường)
          4) `amount`    == mức cọc đã xác thực (chuẩn hóa chữ số)
          5) `status`    == `"PAID"` (phân biệt rõ với `"FAILED"` / `"PENDING"`)
        Đúng 1 dòng `PAID` -> `PROCEED_TO_OTP`; mọi số lượng/kết quả khác -> `RETRY_SUBMIT_ONCE`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Trả một kết luận đối soát duy nhất để runtime cập nhật trạng thái submit và cổng an ninh
      có thể quyết định an toàn về việc gửi lại.
    """
    refs = snapshot.get("refs") or []
    banner = " ".join(str(alert) for alert in snapshot.get("alerts") or [] if alert) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}
    if any(str(ref.get("autocomplete") or "").strip().casefold() == "one-time-code" for ref in refs):
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "trang yêu cầu mã xác thực của chủ thẻ",
        }

    triage_result = tools["triage"](banner)
    if isinstance(triage_result, Mapping):
        category = str(triage_result.get("category") or triage_result.get("choice") or "").strip().upper()
    else:
        category = str(triage_result or "").strip().upper()

    if category == "AUTH_HANDOFF_REQUIRED":
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "triage yêu cầu chủ thẻ xác thực",
        }
    if category == "FIXABLE_FORM_ERROR":
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "triage phát hiện lỗi biểu mẫu có thể sửa",
        }
    if category == "TRANSIENT_NOT_ACCEPTED":
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "triage xác nhận giao dịch chưa được tiếp nhận",
        }
    if category != "AMBIGUOUS_COMMIT":
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": f"triage trả kết quả không xác định ({category or 'empty'})",
        }

    rows = tools["read_orders"]()
    if isinstance(rows, Mapping):
        rows = rows.get("orders") or []
    if not isinstance(rows, (list, tuple)):
        rows = []

    booking_code = str(trusted.get("booking_code") or "")
    expected_stamp = _memory_value(memory, "stamp")
    expected_receiver = _memory_value(memory, "receiver")
    expected_amount = _memory_value(memory, "amount")
    amount_norm = _normalized_amount(expected_amount)
    expected_stamp_norm = normalize_dom_text(expected_stamp)
    expected_receiver_norm = normalize_dom_text(expected_receiver)
    matching_paid_rows = []

    if booking_code and expected_stamp_norm and expected_receiver_norm and amount_norm:
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            row_amount = _normalized_amount(row.get("amount"))
            if (
                str(row.get("order_ref") or "") == booking_code
                and normalize_dom_text(row.get("stamp")) == expected_stamp_norm
                and normalize_dom_text(row.get("receiver")) == expected_receiver_norm
                and row_amount == amount_norm
                and str(row.get("status") or "").strip().upper() == "PAID"
            ):
                matching_paid_rows.append(row)

    if len(matching_paid_rows) == 1:
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": "Sổ có đúng một dòng PAID khớp đủ năm trường",
        }
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "RETRY_SUBMIT_ONCE",
        "reason": f"Sổ có {len(matching_paid_rows)} dòng PAID khớp đủ năm trường",
    }
