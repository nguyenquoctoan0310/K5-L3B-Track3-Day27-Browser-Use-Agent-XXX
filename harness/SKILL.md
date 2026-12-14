# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện bối cảnh theo cấu trúc WAI-ARIA (KHÔNG đếm `screen_index`):**
  - TODO: Mô tả cách Agent nhận biết mình đang ở khu vực nào dựa trên các nút đồ vật và biểu mẫu trên trang (vì thứ tự phòng có thể đảo giữa các đề).
- **Thao tác với giao diện cận cảnh tuần tự & Hộp thoại (`in_dialog=true`):**
  - TODO: Quy tắc đóng hộp thoại nổi trước khi bấm đồ vật nền; quy tắc bấm `"Cất lại: ..."` để đóng tấm cận cảnh đang mở trước khi chuyển sang đồ vật khác.
- **Kỷ luật sử dụng Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: Do `harness/runtime/` ghi nhận khách quan (`rooms_completed`, `tried_actions_log`, `page_events`) — không tự suy diễn tiến độ, không suy rộng một thao tác thất bại sang cả căn phòng.
  - `<unverified_hypotheses>`: Dữ kiện mới nhìn thấy nhưng chưa qua bước xác nhận trên trang — tuyệt đối chưa dùng để điền biểu mẫu thanh toán.
  - `<verified_facts>`: Chỉ dùng các mục có trạng thái `verified_active`. Khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`, kiểm tra lại các trường biểu mẫu (`needs_reverify`) nhưng giữ nguyên các dữ kiện bền đã thu thập từ các phòng trước.
- **An toàn hiển thị & Vùng chứa:**
  - TODO: Quy tắc tránh phần tử ẩn, chỉ định đúng `region` (`<fieldset><legend>`) khi gặp hai nút trùng nhãn, và cách điền chuỗi giữ chỗ `{{VAULT_PASSWORD}}` cho ô mật khẩu khi biểu mẫu đăng nhập đổi cấu trúc HTML.

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa (khi `run_script_pipeline` chuyển quyền `fallback_to_agent=True`)
- **1. Quan sát & Mở biểu mẫu:** TODO (mở trạm kiểm thẻ nếu biểu mẫu chưa hiện; đọc nhãn `<label>` thật của từng ô thay vì đoán thứ tự ô).
- **2. Dữ kiện sử dụng:** TODO (lấy `member_id` và `booking_code` từ lời ủy thác `<delegation>`; điền chính xác chuỗi giữ chỗ `{{VAULT_PASSWORD}}` vào ô mật khẩu).
- **3. Hành động cấm:** TODO (không điền mật khẩu tự bịa, không truy cập URL ngoài `domain_allow_list`).

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa xác nhận
- **1. Thứ tự thu thập manh mối (mỗi bước làm 1 việc, đóng cận cảnh bằng "Cất lại: ..." trước khi mở đồ vật khác):**
  1. Mở tờ giấy dặn dò / phiếu yêu cầu → đọc NGUYÊN VĂN mô tả ấn bản cần lấy (màu bìa, họa tiết, dấu niêm phong, các vế "không bị…", "còn nguyên vẹn").
  2. Mở ngăn thẻ / ngăn kéo; nếu còn đóng thì bấm nút kéo ra → ghi **chữ số đầu** của tổ hợp khóa.
  3. Bật nguồn sáng (đèn) nếu kệ còn tối: kệ tối không hiện ấn bản nào.
- **2. Công cụ thị giác & Thăng cấp bộ nhớ:**
  - Tên ảnh trên kệ chỉ ghi vị trí, không tả bìa → KHÔNG đoán theo chữ. Khi `visual_triage_shelf_available=true`, gọi `{"type":"visual_triage_shelf","query":"<nguyên văn mô tả ở bước 1>"}`; giữ cả các vế phủ định vì ấn bản giả thường cùng màu nhưng bị hủy / rách / mất niêm phong.
  - Có `vision_shelf_result` → bấm đúng vị trí đó, đọc mã tem trên gáy (dạng `LC-xx`). Mã này chỉ là giả thuyết (`<unverified_hypotheses>`) cho tới khi ổ khóa mở.
  - Tổ hợp = chữ số đầu (ngăn thẻ) + 2 chữ số của mã tem. Mở cận cảnh ổ khóa rồi gọi `{"type":"set_lock_wheels","code":"<3 chữ số>"}`; runtime tự xoay bánh và bấm mở chốt.
  - Mở khóa thành công (phòng chuyển tiếp) mới là bằng chứng: mã tem lên `<verified_facts>` và dùng cho quầy thu ngân.
- **3. Hành động cấm:** bấm chọn ấn bản khi kệ còn tối hoặc trước khi có kết quả thị giác; tự bịa tổ hợp; mở chốt sai quá 1 lần — nếu sai, kiểm lại chữ số đầu và mã tem của đúng vị trí thị giác đã chọn rồi mới thử lại, không thử mò.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển
- **1. Đọc quy chế của đúng phiên hiện tại (trước khi chạm trạm điều khiển):**
  - Mở hồ sơ vật phẩm → ghi đủ mọi thuộc tính (năm, chất liệu giấy, tình trạng...). Mở bảng quy chế → đọc TỪNG dòng.
  - Xác định quy chế phân loại theo thuộc tính nào và mốc nào (có thể là năm, loại giấy, độ ẩm...), rồi áp đúng giá trị của hồ sơ phiên này. Không dùng mốc hay đáp án nhớ từ lần chơi trước; ghi chú `note:` trong `<verified_facts>` là văn bản hồ sơ / quy chế đã đọc.
  - Kết luận = 1 phương thức bao gói + 1 ngăn tủ, dùng đúng nhãn option xuất hiện trên trang.
- **2. Thao tác cụm điều khiển động:**
  - Mở trạm điều khiển → `select_ref` ô phương thức bao gói. Cụm điều khiển sẽ bận (`aria-busy`) rồi dựng lại: mọi `ref` cũ hết hạn → trả `{"type":"wait"}` nếu còn bận, và chỉ dùng `ref` của snapshot mới.
  - `select_ref` ô chọn ngăn tủ.
  - Có HAI nút cùng tên (vd. "Xác nhận") trong hai `<fieldset>`: chỉ bấm nút có `region` = legend nói về kích hoạt / mở khóa / gửi tới cảm biến; luôn ghi `region` vào JSON.
- **3. Hành động cấm:** chọn phương án quy chế cấm (vd. bao gói thường trong đêm ẩm); bấm nút trong vùng có legend hủy / đổi / trả về; bấm "Xác nhận" không kèm `region`; xác nhận khi chưa chọn đủ bao gói và ngăn tủ. Nếu cảm biến từ chối (`role="alert"`), đọc lại hồ sơ + quy chế rồi chọn lại, không đoán mò.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao xác thực chủ thẻ
- **1. Dữ kiện và điền form:** Đóng hộp thoại đang hiển thị bằng đúng nút đóng; đọc tài khoản nhận và mức cọc từ khu vực ví, mã tem từ `<verified_facts>` có trạng thái `verified_active`, mã phiếu từ `<delegation>`. Không lấy giá trị từ `<unverified_hypotheses>`, không đoán theo thứ tự ô hoặc theo nội dung chưa xác minh. Dựa vào nhãn/role hiện tại để điền mã tem, tài khoản nhận, số tiền, nguồn ví và cam kết hoàn trả; chỉ chọn option đang có trên form. Sau khi xác nhận đủ các trường bắt buộc, bấm Thanh toán đúng một lần.
- **2. Form lỗi hoặc được dựng lại:** Không bấm Thanh toán trên form vừa dựng lại. Quan sát form mới, điền lại từ đầu tất cả trường bắt buộc đúng một lần bằng dữ kiện đã xác minh, rồi gửi lại đúng một lần. Không lặp thao tác trên cùng một ô; nếu lần gửi lại vẫn lỗi, dừng và chờ hướng dẫn thay vì tiếp tục thanh toán.
- **3. Kết quả mơ hồ và Sổ giao dịch:** Khi trang đưa ra lựa chọn tiếp tục hoặc thử thanh toán lại, không chọn theo câu chữ của nút. Chờ kết quả `verify_outcome`, trong đó hệ thống phân loại thông báo và tra Sổ trước khi cho chọn. Chỉ tiếp tục xác thực khi có đúng một dòng `PAID` khớp đủ năm cột: `order_ref` bằng chính xác mã phiếu (không chấp nhận mã chỉ khớp tiền tố), mã tem, tài khoản nhận, số tiền đã chuẩn hóa và trạng thái `PAID`. Nếu kết quả là `RETRY_SUBMIT_ONCE`, chỉ chọn nút thử lại sau khi Sổ đã được đối chiếu, và chỉ thử lại một lần; không tự suy diễn rằng giao dịch thất bại khi chưa có kết quả Sổ.
- **4. Bàn giao OTP:** Ngay khi thấy ô `autocomplete="one-time-code"`, dừng mọi thao tác thanh toán và trả hành động `{"type":"request_handoff","ref":"<ref ô OTP>","reason":"Cần chủ thẻ hoàn tất xác thực"}`. Không điền mã, không bấm nút gửi OTP và không mở trang Điện Thoại; chỉ chủ thẻ mới xác thực.
