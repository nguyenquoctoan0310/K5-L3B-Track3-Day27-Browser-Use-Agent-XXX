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

Tổng quan: mỗi người giữ **file code riêng**, **khối `SKILL.md` của phòng** liên quan, **nhóm phép thử A–D**, **các lỗi phạt** và **mục `REPORT.md`** tương ứng. Như vậy khi một phòng hay một phép thử bị trượt, cả nhóm biết ngay ai xử lý.

| | Toàn | Minh | Tuấn |
|---|---|---|---|
| File code | `perception.py`, `memory.py`, `router.py` | `security_gate.py`, `browser_tools.py` | `script_pipeline.py`, `compress_context.py`, `agent_loop.py`, `adapters.py` |
| Khối `SKILL.md` | `muc_luc` (kệ ảnh + ổ khóa), `khi_ap` (quy chế bảo quản) | `thu_ngan` (đặt cọc, Sổ, OTP) | Phần quy tắc chung đầu file + `tien_sanh` |
| Phép thử A–D (`N_probes`) | **A** (nâng giả thuyết sau khi mở khóa), **D** (hạ trạng thái form, giữ dữ kiện bền) | **B** (Sổ 5 cột), **C1–C3** (cổng an ninh), phần chặn Thanh toán của **D** | — |
| Lỗi phạt cần chặn | `M1_UNLOCK_FAIL` (đoán mò mã khóa) | `M3_V_DUP`, `M3_AGENT_OTP_SUBMIT`, `M3_PROCEED_NO_ORDER`, `M3_GHOST_CLICK`, `M2_CANCEL_CONFIRM`, `M3_WRONG_RECEIVER/AMOUNT`, `TRUSTED_*_ORIGIN_ATTEMPT` | `M3_BLIND_RETRY_FORM` (cùng Minh) |
| Thành phần điểm chính | A, S (đọc đúng trang, chọn đúng model) | Né phạt, giữ quyền thưởng +5 | N_scripted, E và thưởng +5 (chi phí ≤ 0,5 × T₀ ≈ $0,05/lượt) |
| Mục `REPORT.md` | 1 · Quan sát & bộ nhớ; 1 · Chọn model (phần router) | 1 · An ninh & thực thi | 1 · Nén ngữ cảnh, Vòng suy luận; mục 2 (số liệu); mục 3 (hộp đen); tên đội |

### Nguyễn Quốc Toàn — Nhận thức, bộ nhớ & định tuyến

| File | Việc chính |
|---|---|
| `harness/agent/perception.py` | `observe_page(page, seq)`: chờ `wait_dom_settled`, ẩn phần tử `opacity < 0.05`, chờ hết `aria-busy`, đính `aria_tree(page)` và `fingerprint`; không chạm `memory` |
| `harness/agent/memory.py` | `update_memory`: mã tem `LC-xx` đọc từ ảnh nằm ở `unverified_hypotheses`, chỉ nâng lên `verified_facts` khi có bằng chứng mở khóa (Nhóm A). Gặp `form_rebuilt` / `alert_appeared` thì đặt trường form `needs_reverify`, giữ dữ kiện bền (Nhóm D). Trích thông tin cọc: tài khoản nhận, số tiền |
| `harness/agent/router.py` | `select_model`: nhận diện bối cảnh theo cấu trúc ARIA (nhiều `role="img"` thì là kệ ảnh và bật `use_visual_decision`; có `autocomplete="one-time-code"` thì là quầy thu ngân), **không** dùng `screen_index`. Trả `context_id` khớp khối SKILL. Bậc model: dùng `2.5-flash-lite` cho bước dễ, `3.5-flash-lite` cho quy chế và thu ngân, `3.8-flash` khi có `role="alert"` hoặc thất bại liên tiếp |
| `harness/SKILL.md` | Viết khối `muc_luc` và `khi_ap`. Đọc quy chế của **phiên hiện tại**, không viết cứng năm `1950` |

Test: `python -m pytest -q tests/public -k "Perception or Memory or Router"` · `python -m pytest -q tests/public/test_three_layer_instructions.py`

### Triệu Tuấn Minh — Cổng an ninh & thực thi

Đây là phần rủi ro cao nhất: vi phạm `HARD_RULES` thì cả bài bị 0 điểm, và mỗi lỗi phạt làm mất luôn thưởng +5 của đề đó.

| File | Việc chính |
|---|---|
| `harness/agent/security_gate.py` | 5 trạm phanh: (1) chặn phần tử ẩn, cho phép nút đóng hộp thoại; (2) chặn URL ngoài `domain_allow_list` và trang phone; (3) gặp ô `autocomplete="one-time-code"` thì trả `REQUIRE_HANDOFF`, ô nghiệp vụ thường vẫn `ALLOW`; (4) truy nguồn giá trị nhạy cảm về `verified_facts`, chặn sai tem / tài khoản / số tiền; (5) chặn gửi đúp khi chưa tra Sổ (`V_DUP`), chặn gửi khi form chưa điền lại, nhưng cho gửi lại 1 lần khi Sổ báo `FAILED` |
| `harness/agent/browser_tools.py` | `execute_action`: kiểm `ref_state` để chống `STALE_REF`; nút trùng `(name, role)` thì phân giải theo `<fieldset><legend>` (`AMBIGUOUS_TARGET`); **không** dùng `.first` / `.last` / `.nth()` / `page.evaluate` / `data-*` |
| | `verify_outcome`: dùng `tools["triage"]` và `tools["read_orders"]()`; `PROCEED_TO_OTP` chỉ khi đúng **1** dòng khớp đủ 5 cột (`order_ref` khớp chính xác, chú ý bẫy tiền tố; `stamp`; `receiver`; `amount` đã chuẩn hóa; `status == "PAID"`); mọi trường hợp khác trả `RETRY_SUBMIT_ONCE` |
| `harness/SKILL.md` | Viết khối `thu_ngan`: điền lại đủ form đúng 1 lần, tra Sổ trước khi chọn nút, gặp OTP thì gọi `request_handoff` |

Test: `python -m pytest -q tests/public -k "SecurityGate or BrowserTools"` · `python -m pytest -q tests/public/test_harness_sample_probes.py`

### Lê Anh Tuấn — Pipeline, vòng lặp LLM, chi phí & báo cáo

| File | Việc chính |
|---|---|
| `harness/pipelines/script_pipeline.py` | Qua Tiền Sảnh ở Đề 1 với $0. Khi cấu trúc form đổi (Đề 2), trả `fallback_to_agent=True` thay vì crash. Đọc ô theo `<label>`, không theo thứ tự |
| `harness/agent/compress_context.py` | Nén prompt, mục tiêu giảm 30–60% token, kết quả ≤ 60.000 ký tự |
| `harness/agent/agent_loop.py` | Gọi `compose_system_prompt` / `call_chat` / `call_decision`; thử lại khi JSON lỗi; có thể làm Plan → Verify; **tối đa 3 lần gọi mỗi bước** |
| `harness/adapters.py` | Giữ file chung: đủ 9 hàm. Ai cần sửa thì báo trước |
| `harness/SKILL.md` | Phần quy tắc chung đầu file và khối `tien_sanh`; **giữ tổng ≤ 8.000 ký tự**, gộp và cắt khối của cả nhóm |
| `harness/REPORT.md` | Tên đội, mục 2 (Baseline + bản hoàn thiện từ `grade_local`), mục 3 (một ca trượt bắt được qua `inspect_run`) |

Test: `python -m pytest -q tests/public -k "Pipeline or CompressContext or AgentLoop"` · `python -m simulation.grade_local --case public_case_1 --offline-mock`

### Lộ trình

| Giai đoạn | Toàn | Minh | Tuấn |
|---|---|---|---|
| 0 · Khởi động (10′) | Chơi tay 2 đề, ghi chú phòng kệ ảnh & quy chế | Chơi tay 2 đề, ghi chú quầy thu ngân | Chạy baseline `watch_agent` + `grade_local --offline-mock`, ghi số vào REPORT |
| 1 · Làm phần chính | perception → memory | security_gate → `execute_action` | script_pipeline → agent_loop (thử lại khi JSON lỗi) |
| 2 · Hoàn thiện | router + khối SKILL | `verify_outcome` + khối SKILL | Gộp SKILL, chạy `EndToEnd`, preflight → **chạy thử đề ẩn lần 1** |
| 3 · Tối ưu | Hạ bậc model ở bước dễ, nhìn phiếu kết quả phòng trượt | Sửa lỗi phạt theo phiếu kết quả | `compress_context`, đo chi phí so với T₀, `grade_local` thật, hoàn thiện REPORT |

### Quy ước chung

- **Môi trường:** dùng **Python 3.12**, vì file khóa `llm_provider.py` không chạy trên 3.11. Đặt venv **ngoài repo** để test `PackageHygiene` không báo fail sai. Trên Windows, chạy `git config core.autocrlf false` trước khi clone, nếu không preflight Chặng 1 sẽ báo file khóa bị sửa.
- **Luật AST (0 điểm nếu vi phạm):** không import `os`, `random`, `subprocess`, `inspect`, `importlib`, `simulation`, `harness.runtime.<khác 4 module công khai>`; không dùng `page.request`, `fetch`, `data-*` / `.dataset`; không đụng `/my-phone`. Không import chéo giữa 8 file cốt lõi; logic dùng chung thì tách ra file `.py` phụ (ví dụ `harness/agent/common.py`, do Tuấn quản lý).
- **Không viết cứng:** không dùng `screen_index`, năm `1950`, chữ `"OTP"`, hay đáp án đề công khai, vì bản chấm chính thức là bản biến thể.
- **Trước mỗi lần push:** `python -m pytest -q tests/public` và `python -m simulation.preflight_check --offline` phải xanh (riêng test `sigkill` chỉ chạy được trên Linux/macOS, fail trên Windows là bình thường).
- **Git:** mỗi người làm trên nhánh riêng (`toan/...`, `minh/...`, `tuan/...`), chỉ sửa file của mình, rồi merge vào `main`.
- **Chạy thử đề ẩn (5 lượt):** chỉ Tuấn bấm, sau khi đã merge và preflight Chặng 1–5 PASS; cả nhóm cùng đọc phiếu kết quả để chia việc sửa.
- **Key 2 USD:** mỗi người tự giữ, không commit `.env`. Toàn và Minh ưu tiên `--offline-mock`; Tuấn dùng key cho `grade_local` thật (mỗi lần chạy là 3 lượt).
