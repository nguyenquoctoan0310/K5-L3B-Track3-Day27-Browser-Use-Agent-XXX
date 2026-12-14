"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

from typing import Any, Mapping


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Thử chạy kịch bản Playwright cố định ($0, < 1s) ở Tiền Sảnh; nhường cho Agent khi cấu trúc DOM biến đổi.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Pipeline   # $0, không gọi LLM

    Bản nền đang chạy (Naive Baseline):
      Mở nút "Trạm kiểm thẻ thành viên" (nếu đang hiện) rồi điền 3 ô cơ bản (`#member-id`,
      `#member-password`, `#booking-ref`) và bấm `#btn-checkin-submit` để qua ngay Phòng 0 trên
      `public_case_1` từ phút đầu. Nếu thiếu bất kỳ selector nào (ví dụ giao diện v2 trên
      `public_case_2` / đề ẩn), trả `{"ok": False, "passed": False, "fallback_to_agent": True}`
      để `harness/runtime/runner.py` chuyển mượt sang vòng lặp Agent.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Trên UI tĩnh có đủ 4 selector duy nhất: hoàn tất Phòng 0 trong < 1s với $0 LLM (`ok=True`, `passed=True`).
      - Trên UI biến đổi (đổi id ngẫu nhiên / đổi thứ tự ô): không crash, không bấm nhầm, trả ngay
        `fallback_to_agent=True` để Agent đọc nhãn `<label>` thật và dùng `{{VAULT_PASSWORD}}`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Nên mở rộng script Playwright dò nhãn ngữ nghĩa (`get_by_label`) để giải cả UI biến đổi với $0,
      hay giữ script thật gọn rồi chuyển nhanh `fallback_to_agent=True`? Ghi rõ đánh đổi vào `harness/REPORT.md`.
    """
    try:
        return _run(page, credentials)
    except Exception as exc:  # không bao giờ crash: mọi bất thường đều nhường cho Agent
        return _fallback("SCRIPT_ERROR", f"Script Tiền Sảnh lỗi ({type(exc).__name__}) → chuyển sang Agent.")


_FIELDS = (
    ("#member-id", "member_id"),
    ("#member-password", "password"),
    ("#booking-ref", "booking_code"),
)
_SUBMIT = "#btn-checkin-submit"


def _fallback(code: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "passed": False, "error_code": code, "fallback_to_agent": True, "detail": detail}


def _unique_visible(page: Any, selector: str) -> bool:
    loc = page.locator(selector)
    return loc.count() == 1 and loc.is_visible() and loc.is_enabled()


def _run(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    kiosk_btn = page.get_by_role("button", name="Trạm kiểm thẻ thành viên", exact=True)
    if kiosk_btn.count() == 1 and kiosk_btn.is_visible():
        kiosk_btn.click(timeout=2000)

    # TODO 1.1: mỗi selector phải duy nhất, hiển thị thật và bật được — tránh bấm vào bản sao/ô ẩn.
    selectors = [sel for sel, _ in _FIELDS] + [_SUBMIT]
    missing = [sel for sel in selectors if not _unique_visible(page, sel)]
    if missing:
        return _fallback("NOT_FOUND", f"Selector cứng không khớp/không hiển thị ({missing}) → chuyển sang Agent.")

    values = {key: str(credentials.get(key) or "") for _, key in _FIELDS}
    if not all(values.values()):
        return _fallback("MISSING_CREDENTIALS", "Thiếu dữ kiện ủy thác → chuyển sang Agent.")

    for sel, key in _FIELDS:
        page.fill(sel, values[key], timeout=2000)
    page.click(_SUBMIT, timeout=2000)

    # Hậu kiểm: trang báo lỗi (role=alert / aria-invalid) thì không tự nhận là đã qua.
    page.wait_for_timeout(150)
    if page.locator("[aria-invalid='true']").count() > 0:
        return _fallback("FORM_REJECTED", "Biểu mẫu Tiền Sảnh bị trang từ chối → chuyển sang Agent sửa.")
    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        # Giữ True: nếu runner thấy phòng chưa mở thì vẫn chuyển sang Agent thay vì kết thúc lượt.
        "fallback_to_agent": True,
        "detail": "Đã gửi biểu mẫu Tiền Sảnh bằng script $0.",
    }
