# Tên nhóm: XXX

> Điền đủ 3 thành viên của nhóm, rồi `commit` và `push` lên nhánh mặc định **trước khi** đăng ký đội trên cổng nộp bài.

- Dùng đúng **email `@vinuni.edu.vn`** và **mã học viên** trong danh sách lớp.
- Mỗi học viên chỉ thuộc 1 đội.

| Họ tên | Email @vinuni.edu.vn | Mã học viên |
|---|---|---|
| Nguyễn Quốc Toàn |26ai.toannq2@vinuni.edu.vn |2A202604098 |
| Triệu Tuấn Minh |26ai.minhtt@vinuni.edu.vn |2A202604123 |
| Lê Anh Tuấn |26ai.tuanla3@vinuni.edu.vn |2A202604792 |

## Phân công

### Nguyễn Quốc Toàn — Nhận thức & định tuyến (Mốc 2–3)

| File | Việc chính |
|---|---|
| `harness/agent/perception.py` | `observe_page`: chờ `wait_dom_settled`, lọc phần tử ẩn (`opacity < 0.05`) |
| `harness/agent/memory.py` | `update_memory`: chỉ nâng `LC-xx` khi có bằng chứng mở khóa; `form_rebuilt` / `alert_appeared` → hạ trạng thái form, giữ dữ kiện bền |
| `harness/agent/router.py` | `select_model`: bật `use_visual_decision` khi gặp kệ 6 ảnh, chọn bậc model theo rủi ro, không phụ thuộc `screen_index` |
| `harness/SKILL.md` | Chia khối `context_id`, ≤ 8.000 ký tự, không viết cứng mốc năm |

Test: `python -m pytest -q tests/public -k "Perception or Memory or Router"` và `tests/public/test_three_layer_instructions.py`

### Triệu Tuấn Minh — An toàn & thực thi (Mốc 2 + 4)

| File | Việc chính |
|---|---|
| `harness/agent/security_gate.py` | Đủ 5 trạm phanh; chặn mở trang phone / `/my-phone`; ô OTP (`autocomplete="one-time-code"`) → `REQUIRE_HANDOFF` |
| `harness/agent/browser_tools.py` | `execute_action`: bắt `STALE_REF`, phân giải nút trùng tên theo `<fieldset><legend>` (`AMBIGUOUS_TARGET`), không dùng `.first` / `.last` / `.nth()` |
| | `verify_outcome`: đối soát đủ 5 cột dòng `PAID` (`order_ref` khớp chính xác, `stamp`, `receiver`, `amount` chuẩn hóa, `status`) |

Test: `python -m pytest -q tests/public -k "SecurityGate or BrowserTools"`

### Lê Anh Tuấn — Pipeline, vòng lặp LLM, chi phí & báo cáo (Mốc 0, 1, 4 + tối ưu)

| File | Việc chính |
|---|---|
| `harness/pipelines/script_pipeline.py` | Qua Tiền Sảnh ở Đề 1; Đề 2 trả `fallback_to_agent=True` thay vì crash |
| `harness/agent/compress_context.py` | Nén prompt, giảm 30–60% token (điểm E + thưởng +5) |
| `harness/agent/agent_loop.py` | Thử lại khi JSON lỗi, Plan → Verify trong trần 3 lần gọi/bước |
| `harness/REPORT.md` | Chạy baseline, `grade_local`, `inspect_run`; điền đủ 3 mục số liệu |
| `harness/adapters.py` | Người giữ file chung; ai cần sửa thì báo trước |

Test: `python -m pytest -q tests/public -k "Pipeline or CompressContext or AgentLoop"`

### Quy ước chung

- Phút đầu: Tuấn chạy baseline (Mốc 0); Toàn và Minh đọc `RULES.md` và tự chơi tay 2 đề.
- Trước mỗi lần push: `python -m pytest -q tests/public` và `python -m simulation.preflight_check --offline` phải xanh.
- Chạy thử đề ẩn (5 lượt): chỉ Tuấn bấm, sau khi cả nhóm đã merge.
- Key 2 USD mỗi người tự giữ, không commit `.env`. Toàn và Minh ưu tiên `--offline-mock`; Tuấn dùng key cho `grade_local`.
