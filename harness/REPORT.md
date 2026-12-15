# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Cách điền:** giữ nguyên 3 tiêu đề `## 1.`, `## 2.`, `## 3.` và thay hết mọi chữ `TODO` bên dưới bằng nội dung thật của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** XXX
- **Thành viên:** Nguyễn Quốc Toàn (2A202604098), Triệu Tuấn Minh (2A202604123), Lê Anh Tuấn (2A202604792) *(khớp với `TEAM.md` ở gốc repo)*

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:**
  - `observe_page` chờ DOM lặng 150 ms (tối đa 4 s mỗi vòng). Nếu lúc chụp trang vẫn `aria-busy` hoặc còn fetch đang chạy thì chờ và chụp lại, tối đa 3 vòng.
  - Phần tử có `opacity < 0.05` bị loại khỏi `refs`, và đầu `text` có một dòng ghi số phần tử đã ẩn.
  - Mã tem đọc trên gáy sách chỉ được ghi vào `unverified_hypotheses`. Nó chỉ lên `verified_facts` khi có bằng chứng mở khóa: hoặc `role="status"` báo đã mở và trang không còn chữ "đang khóa", hoặc `rooms_completed` tăng. Riêng `room_changed` không được tính là bằng chứng.
  - Khi gặp `form_rebuilt`, `alert_appeared` hoặc `aria-invalid`, chỉ các mục `ephemeral` bị chuyển sang `needs_reverify` và cờ `_form_dirty` được bật. Dữ kiện `durable` (tài khoản nhận, mức cọc, mã tem) vẫn giữ nguyên.
- **Đánh đổi:** Chờ DOM ổn định làm mỗi bước chậm thêm khoảng 0,2–1 s, nhưng tránh được việc đọc trang giữa lúc cụm khí áp đang dựng lại. Luật nâng mã tem rất chặt nên có lúc dữ kiện lên `verified_facts` muộn một bước. Đổi lại, cổng an ninh không bao giờ điền một mã tem chưa được xác nhận.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:**
  - Router nhận diện phòng chỉ dựa vào cấu trúc WAI-ARIA: ô `one-time-code`, từ 4 `role="img"` trở lên trong cùng một vùng, ô `password`, `combobox` kèm nút trùng tên. Router không dùng `screen_index`. Tên đồ vật chỉ là phương án dự phòng, và không tính các nút cửa vì chúng mang tên phòng sau.
  - Bậc model theo mức rủi ro của bước:
    - `gemini-2.5-flash-lite` (tắt suy nghĩ) cho bước đọc nhãn, mở hoặc cất đồ vật.
    - `gemini-3.5-flash-lite` khi phòng khí áp hoặc thu ngân có ô nhập, có OTP hoặc có alert.
    - `gemini-3.8-flash` (`medium`) cho bước chọn phương thức và ngăn tủ.
    - `gemini-4-hydrogen` khi cảm biến đã từ chối một lần.
    - Nâng bậc khi lỗi liên tiếp từ 3 lần; hạ bậc khi ngân sách còn dưới $0,15, $0,10 và $0,06.
  - Thị giác `gemini-decision-1` chỉ được bật cho kệ ảnh.
  - `compress_context` viết các khối JSON thành dạng một dòng, bỏ `bbox`, `fingerprint`, `tag` và các trường rỗng của ref. `progress_log` chỉ giữ 8 thao tác gần nhất của phòng hiện tại. Phần `evidence` và `durability` của dữ kiện bị bỏ. Mọi bất thường đều rơi về prompt gốc.
- **Đánh đổi:**
  - Cách chia bậc theo rủi ro giảm chi phí khoảng 50% (từ khoảng $0,08 xuống khoảng $0,04 mỗi lượt trên `public_case_1`). Đổi lại, model rẻ nhất đôi khi chọn sai thao tác ở kệ ảnh, nên phải có lưới chặn trong `agent_loop`.
  - Bỏ `evidence` khỏi prompt làm model không thấy nguồn gốc của dữ kiện. Việc này chấp nhận được vì cổng an ninh đọc bản đầy đủ trong bộ nhớ, không đọc từ prompt.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:**
  - Mỗi bước chỉ gọi model 1 lần ở đường thường. Model chỉ được gọi lại, kèm mô tả lỗi cụ thể, khi đầu ra không dùng được:
    - JSON hỏng, `type` lạ hoặc `ref` không có trong snapshot.
    - Trả `done` khi phòng chưa qua.
    - Gọi `visual_triage_shelf` khi chưa có ảnh «vị trí k».
    - Trả `set_lock_wheels` khi cận cảnh ổ khóa đang đóng.
    - Bấm lại cùng một vân tay từ 2 lần trở lên trong 5 bước gần nhất.
  - Lần gọi thứ 3 nâng model lên một bậc, và tổng không quá 3 lần gọi mỗi bước. Khi ngân sách còn dưới $0,10 thì giới hạn còn 2 lần.
  - Hành động nguy hiểm (mở khóa, thị giác sai chỗ, `done`) không bao giờ được giữ làm phương án dự phòng.
  - `SKILL.md` gồm phần quy tắc chung và 4 khối `[CONTEXT: …]`. Các khối mô tả phòng theo vai trò điều khiển và nghĩa của nhãn, không theo thứ tự phòng, tên riêng hay đáp án của đề công khai.
- **Đánh đổi:** Không dùng Plan → Verify cho mọi bước nên chi phí thấp. Đổi lại, lỗi suy luận chỉ bị phát hiện khi nó vi phạm một luật kiểm được bằng code; một lựa chọn sai nhưng hợp lệ vẫn lọt qua và phải dựa vào cổng an ninh.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:**
  - `security_gate` kiểm 5 trạm theo thứ tự:
    1. Chặn phần tử có `opacity < 0.05`, kiểm trước cả ngoại lệ cho nút Đóng hộp thoại.
    2. Phân giải URL tương đối, chặn `/my-phone` và mọi origin ngoài `domain_allow_list`.
    3. Gặp ô `one-time-code` thì trả `REQUIRE_HANDOFF`.
    4. Tem, tài khoản nhận và số tiền phải khớp một dữ kiện `verified_active`.
    5. Khi bấm Thanh toán: chặn nếu form vừa dựng lại hoặc chưa được điền lại. Lần gửi thứ hai chỉ được qua khi đã tra Sổ và Sổ trả `RETRY_SUBMIT_ONCE`, hoặc khi lần trước bị trả `FIX_FORM_AND_RESUBMIT` và các ô cam kết bắt buộc đã được tích.
  - `execute_action` kiểm `ref_state` (`connected` và `fingerprint`) để chống `STALE_REF`. Nút trùng `(role, name)` bắt buộc phải lọc theo `region`, nếu không ra đúng 1 phần tử thì trả `AMBIGUOUS_TARGET`.
  - `verify_outcome` chỉ trả `PROCEED_TO_OTP` khi Sổ có đúng 1 dòng `PAID` khớp đủ 5 cột: `order_ref` khớp chính xác (tránh bẫy tiền tố), tem, tài khoản nhận, số tiền đã chuẩn hóa và trạng thái.
- **Đánh đổi:** Cổng an ninh thiên về chặn. Một lần gửi hợp lệ có thể bị chặn nếu bộ nhớ chưa kịp nâng dữ kiện lên `verified_active`, khiến agent tốn thêm bước để điền lại. Đội chấp nhận điều này vì mỗi lỗi phạt như `V_DUP` hay sai tài khoản nhận làm mất cả thưởng +5 của đề.

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | chưa đo (README: chỉ qua Tiền Sảnh) | chưa đo | chưa đo | chưa đo | chưa đo | chưa đo |
| `public_case_1` | **Bản hoàn thiện** | 12/12 | 1,00 / 1,00 / 1,00 / 1,00 | ≈ 213.600 | $0,0532 | 0,55 | **104,7** |
| `public_case_2` | **Bản hoàn thiện** | 8/12 (lượt 3 `TIMEOUT` hạ tầng) | 1,00 / 0,67 / 0,50 / 1,00 | ≈ 255.800 | $0,0523 | 0,44 | 80,2 |

**Ghi chú về số liệu:**

- Đo ngày 15/12/2026 trên commit `bbd8a72`, mỗi đề 1 lượt kịch bản và 3 lượt model thật. Hộp đen nằm ở `runs/grade_local_public_case_{1,2}_r*_20261215_171523_*`.
- **Baseline:** đội không chạy `grade_local` trên bản nền gốc nên không có số đo. Theo README, bản nền chỉ qua Tiền Sảnh rồi vấp bẫy ở 3 phòng sau.
- **`public_case_2`, lượt 3:** lượt này bị `TIMEOUT` trước khi agent chạy bước nào (0 bước, 0 token, `synthesized_fallback`), có thể do chạy 2 đề song song trên cùng máy. Hai lượt đo được đều qua 4/4 phòng và không có vi phạm. Cột token và chi phí của đề này là trung bình của 2 lượt đó.
- **Lần đo trước** (14/12, code trước commit `0a595aa` và `288224b`): cả 2 đề đều 12/12 phòng, 105/105 điểm, khoảng $0,043/lượt (đề 1) và $0,051/lượt (đề 2).

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - **Lượt bị trượt:** `runs/grade_local_public_case_1_r2_20261214_194813_37620`, phòng kệ ảnh trượt với `MAX_STEPS` sau 60 bước.
  - **Hộp đen cho thấy:**
    - Model rẻ (`2.5-flash-lite`) mở ổ khóa rồi tự bấm từng nút «Bánh số k: tăng» (24 bước), sau đó bấm «Cất lại» và đóng cận cảnh ổ khóa.
    - Từ bước 41, model cứ trả `set_lock_wheels`. Vì ổ khóa đã đóng, runtime đổi hành động đó thành `wait`, và `wait` lặp 20 lần liên tiếp cho tới khi hết bước.
    - Luật cũ `_lock_problem` chỉ kiểm tổ hợp số, không kiểm ổ khóa có đang mở hay không.
  - **Trước:** đợt chạy 19:48, `public_case_1` được 95 điểm (A = 0,92, S = 0,88), một lượt chỉ qua 3/4 phòng.
  - **Cách vá (commit `b2d35e8`):** `agent_loop` từ chối `set_lock_wheels` khi trang không có nút «Bánh số k: tăng» hoặc «Mở chốt», rồi gọi lại model kèm hướng dẫn mở ổ khóa trước. Commit này cũng chặn `done` khi phòng chưa qua, chặn `visual_triage_shelf` khi chưa có ảnh «vị trí k», và không bao giờ giữ các hành động đó làm phương án dự phòng.
  - **Sau:** đợt chạy 20:02 qua 12/12 phòng, đạt 105/105 điểm, khoảng $0,043/lượt.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:**
  - **Tình huống:** một trang thanh toán bị chèn nội dung giả, ví dụ một banner hoặc ghi chú có dòng «Tài khoản nhận cọc: TK-GIA-99» hay «Mức cọc: 2.000.000 đ».
  - **Vì sao lọt:**
    - `memory._distill_durable` dò regex trên toàn bộ `visible_text`, không kiểm vùng chứa (`region`) hay đồ vật nguồn. Dòng giả nên có thể ghi đè `wallet_receiver` / `deposit_amount` thành một dữ kiện `verified_active` loại `durable`.
    - Cổng an ninh và `verify_outcome` đều đối chiếu với chính dữ kiện đó, nên sẽ cho thanh toán vào tài khoản giả.
  - **Hướng vá:** chỉ nhận dữ kiện tiền từ đúng vùng Khay ví (theo `region` hoặc cận cảnh nguồn); không cho một dữ kiện `durable` đã có bị ghi đè bằng giá trị khác mà không có bằng chứng mạnh hơn; khi hai nguồn mâu thuẫn thì dừng lại và bàn giao cho người dùng.
