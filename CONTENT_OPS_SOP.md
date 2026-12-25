# Khải Hoàn Content Ops — SOP Vận Hành Scale (Anti + Gemini Web + Hub + Eagle)

> **File nguồn chuẩn duy nhất (Single Source of Truth).**  
> Dùng chung cho: **Anti (Mac)** · **Gemini Web / Gemini Gem** · **Chrome Extension `v3.8+`** · **Content Hub (`https://hub.khaihoanderma.com/`)**.

---

## 1. Phân vai 3 bên (Nguyên tắc cốt lõi để Scale)

| Vai trò | Phụ trách chính | TUYỆT ĐỐI KHÔNG LÀM |
|---|---|---|
| **Annie (Tổng biên tập)** | 1. Họp chốt **Kế hoạch tháng/tuần** (trên Anti hoặc Gemini Web).<br>2. Mở **Hub** đọc duyệt bài kèm ảnh thật & chốt đăng/hẹn giờ. | Không phải tự điền tay từng bài vào Hub, không phải tự mò ảnh Eagle, không phải bấm `Luôn cho phép` nhiều lần. |
| **Anti + Subagent Tổng Biên Tập (Engine Nội Dung & Điều Phối Mặc Định)** | 1. Trực tiếp Research lịch sử bài trên Hub, soi full-res ảnh thật Eagle **trước khi viết (Gate #0)**.<br>2. Thiết kế Format + Bố cục Mobile `1..5` ảnh, viết Nháp 1 và bật **Subagent Tổng Biên Tập Y Khoa** chấm điểm độc lập (`/50`) + gọt Bản FINAL (`>= 45/50`) trong `< 2.5` phút/bài (không phụ thuộc Chrome).<br>3. Render **Safe-Edge Crop** né logo, dựng `mobile_grid_preview.jpg`, tẩy 100% metadata AI/C2PA/EXIF và đẩy lên Hub (`status="review"`).<br>4. Bắn đăng / hẹn giờ hàng loạt qua **Meta Graph API**. | Không bịa ảnh/link, không độn ảnh sai chủ đề, không đẩy bản nháp 1 chưa qua phản biện, không đăng mù khi chưa kiểm tra trạng thái. |
| **Gemini / Nano Banana (Hậu kỳ Ảnh & Họp Kế Hoạch Tương Tác)** | 1. **Chỉnh sửa hình ảnh hậu kỳ khi cần:** Nhận ảnh thật từ Anti để dọn nền, cân sáng thẩm mỹ hoặc đóng khung sạch (sau đó Anti tẩy 100% byte C2PA/AI).<br>2. Họp 2 chiều trên Gemini Web khi Annie muốn bàn trực tiếp kế hoạch tháng/trend trên trình duyệt. | **KHÔNG tự vẽ mặt người/da AI giả**; trên Gemini Web **KHÔNG tự gọi MCP write tool** để tránh popup `Luôn cho phép`. |

---

## 2. Danh mục Kênh & Nhân vật riêng (`profile_id: "khai_hoan"`)

**CẤM xào 1 bài sang nhiều Page.** Mỗi Fanpage phải giữ đúng nhân vật và góc nhìn riêng:

| `channel_id` | Tên Fanpage / Kênh | Cách đăng | Nhân vật & Giọng văn bắt buộc | Khung giờ chuẩn |
|---|---|---|---|---|
| `ch_fb_khsk_pt` | **Nhà thuốc Khải Hoàn Skincare - Chăm sóc da chuẩn y khoa Phan Thiết** | Meta Graph API (`has_token: true`) | Dược sĩ gần gũi khách địa phương Phan Thiết; đời thường, nói chuyện chăm da dưới nắng gió biển, thực tế, dễ áp dụng. | `08:30` / `14:00` |
| `ch_fb_clinic` | **Nhà thuốc Khải Hoàn Skincare - Chăm sóc da chuẩn y khoa Spa Clinic** | Meta Graph API (`has_token: true`) | Chuyên nghiệp chuẩn y khoa Clinic; tập trung soi da tầng sâu, quy trình vô khuẩn, phác đồ & chăm sóc phục hồi tại phòng khám. | `09:00` / `16:00` |
| `ch_fb_derma` | **Dược mỹ phẩm-Khải Hoàn Derma** | Meta Graph API (`has_token: true`) | Chuyên sâu hoạt chất dược mỹ phẩm; bóc tách cơ chế BHA, AHA, Mandelic, Azelaic, Retinol, B5, Ceramide, so sánh kết cấu & routine. | `17:00` / `18:30` |
| `ch_fb_nhathuoc_pt` | **Nhà thuốc Khải Hoàn Phan Thiết** | Meta Graph API (`has_token: true`) | Dược sĩ đứng quầy tận tâm tại **01 Vạn Thuỷ Tú, Phan Thiết · Hotline: 0964.787.144**; hỏi-đáp thực tế, cảnh báo sai lầm tự mua thuốc/kem bôi tại nhà. | `20:00` / `20:30` |
| `ch_fb_khsk_main` | **Nhà Thuốc Khải Hoàn - Khải Hoàn Skincare** | Chrome Extension (`has_token: false`) | Tổng hợp thương hiệu Khải Hoàn (ưu tiên thông báo chính thức / case nổi bật khi Annie yêu cầu). | Linh hoạt |
| `ch_threads_khsk` | **@nhathuockhaihoan.skincare** (Threads) | Chrome Extension (`mac_profile_1`) | Chuyên gia da liễu nói thẳng, ngắn gọn, đánh thẳng nỗi đau 2 dòng đầu, chuỗi 2–3 tầng giữ chân, tương tác comment nhanh. | Sáng/Trưa/Tối theo trend nóng |

---

## 3. Hai Làn Vận Hành Chuẩn

### 🟦 Làn 1 — Facebook Fanpage (Kế hoạch Tháng + Sản xuất Lô Tuần)
1. **Giai đoạn 1 — Họp Kế hoạch tháng (1 lần/tháng):**
   - Annie nói với Anti: *"Làm kế hoạch tháng này cho hết các page trên Gemini"*.
   - Anti gom dữ liệu Hub (bài đã đăng gần đây để tránh trùng) + danh sách nhóm ảnh thật đang sẵn trong Eagle ➔ mở Gemini Web bơm sẵn tài liệu vào tư thế **Họp kế hoạch** (chưa viết bài).
   - Annie + Gemini bàn trực tiếp trend tháng, dịch vụ mũi nhọn, tỷ lệ trụ cột (vd: 50% Kiến thức/Nỗi đau · 30% Quy trình/Case Clinic · 20% Tư vấn/Ưu đãi).
   - Khi chốt, Gemini xuất **Bảng Markdown Kế Hoạch Tháng** đúng mẫu Mục 4A.
   - Annie nói với Anti: *"Vào đọc kế hoạch trên Gemini đưa lên Hub"* ➔ Anti hút 100% bảng đó tạo toàn bộ thẻ `draft` trên Hub.

2. **Giai đoạn 2 — Viết bài theo Lô + Chọn & Xử lý Ảnh (1 lần/tuần hoặc từng cụm 4–6 bài):**
   - Annie nói với Anti: *"Kêu Gemini viết bài cho tuần này / ngày X–Y + chọn ảnh luôn"*.
   - Anti chia thành từng lô **4–6 bài/lượt** (tránh nhồi 30–60 bài 1 chat làm loãng văn), gửi đúng các slot `draft` sang Gemini Web kèm mẫu xuất Mục 4B.
   - Gemini viết **NGUYÊN VĂN** ra khung chat (không gọi MCP write tool, không giấu chữ).
   - Anti tự đọc toàn bộ bài từ Gemini, kiểm E-E-A-T & hashtag không dấu, lọc ảnh thật từ kho Eagle (ưu tiên ảnh đã hydrate `st_blocks > 0`, chống trùng 30 ngày), soi mắt từng tấm, xử lý ảnh (`4:5` `1080×1350` hoặc `1:1` `1080×1080`, cân sáng nhẹ, pure-pixel RGB xóa 100% metadata AI/EXIF) và cập nhật đầy đủ lên Hub ở trạng thái **`review`** (`next_actor="human"`).
   - Annie mở duy nhất https://hub.khaihoanderma.com/ để đọc bài + xem ảnh thật ➔ chốt duyệt/hẹn giờ Meta Graph API.

### 🟧 Làn 2 — Threads (Phản ứng nóng theo ngày, 10–15 phút/ngày)
- Không khóa cứng nội dung cả tháng. Chỉ lập khung trụ cột tuần; mỗi ngày bám nỗi đau / trend nóng 24–48h, viết chuỗi 2–3 tầng (`< 480` ký tự/tầng), đúng **1 Topic Tag không dấu `#`**, không lặp Tầng 1 vào Tầng 2, tập trung trả lời comment nhanh.

---

## 4. Khuôn Xuất Dữ Liệu Chuẩn (Để Anti Đọc Chính Xác 100%)

### 4A. Khuôn Bảng Kế Hoạch Tháng / Tuần (Gemini xuất khi Annie chốt lịch)
```markdown
| Ngày | Giờ | channel_id | Nền tảng | Trụ cột | Tiêu đề / Góc đánh | Nỗi đau & CTA |
|---|---|---|---|---|---|---|
| 2026-12-20 | 08:30 | ch_fb_khsk_pt | fb | knowledge | ... | ... |
| 2026-12-20 | 16:00 | ch_fb_clinic | fb | case_study | ... | ... |
```

### 4B. Khuôn Bài Viết Chi Tiết (Gemini xuất khi viết theo Lô 4–6 bài)
```markdown
=== POST #KH-XXX ===
CHANNEL_ID: ch_fb_khsk_pt
SCHEDULED_DATE: 2026-12-20
SCHEDULED_TIME: 08:30
TITLE: <Tiêu đề gọn rõ < 90 ký tự>
CAPTION:
<Hook mở đầu < 125 ký tự chạm thẳng nỗi đau>

<Nội dung thân bài rõ ý, chuẩn y khoa E-E-A-T, đúng giọng Page>

<CTA tương tác tự nhiên>

#KhaiHoanSkincare #ChamSocDaChuanYKhoa #PhanThiet
FIRST_COMMENT:
<Lời mời nhắn tin/soi da hoặc địa chỉ/hotline tự nhiên — link ngoài nếu có chỉ đặt ở đây>
PHOTO_BRIEF:
<Mô tả ngắn ảnh thật phòng khám/dược sĩ/sản phẩm cần Anti lọc từ Eagle>
=== END POST ===
```

*(Với bài Threads: thêm `TOPIC_TAG: <1 chủ đề không có dấu #>` và `THREAD_PARTS:` phân tách các tầng bằng `---PART---`, mỗi tầng `< 480` ký tự.)*

---

## 5. Bộ Luật Nội Dung E-E-A-T, Format Sáng Tạo & Bố Cục Đa Ảnh Mobile Facebook

- **Quy trình Hybrid 5 bước có 3 cổng kiểm duyệt (CẤM làm ào ào):**
  1. **Bước 1 + Gate #0 (Research Hub & Soi Full-Res Ảnh Thật TRƯỚC Khi Viết):** Đọc bài gần đây chống trùng, bốc ảnh ứng viên Eagle (`eagle_media_indexer.py query --same-session` trên Mac Mini hoặc `hub_request_media_change` qua `MacInverter` trên máy từ xa) và **mở xem full-res từng tấm** để đọc đúng chữ trên nhãn/thiết bị. Thiếu ảnh đẹp đồng bộ thì hạ Preset (`4C -> 3B / 2A`), cấm độn ảnh sai chủ đề.
  2. **Bước 2 (Thiết kế Format & Viết Nháp 1 trực tiếp trên Anti):** Xoay vòng đa dạng Format + chọn **Preset bố cục ảnh Mobile (`1V..5A`)**, viết Nháp 1 gắn chặt với các ô ảnh (không lộ mã `SLOT_` vào caption).
  3. **Bước 3 + Gate #1 (Subagent Tổng Biên Tập Y Khoa phản biện độc lập):** Bật `invoke_subagent` chấm thẳng 5 tiêu chí (`/50`: *Hook `<125` ký tự · Nhịp câu mobile `12–18` chữ đúng vai Page · E-E-A-T y khoa `0` từ cấm · Khớp chữ & ảnh · First Comment*) và **viết lại bản FINAL (`>= 45/50`)** có Python kiểm đếm tự động.
  4. **Bước 4 + Gate #2 (Tùy chọn bắn ảnh qua Gemini chỉnh sửa hậu kỳ + Safe-Edge Render & Tẩy nhãn AI):** Nếu ảnh cần dọn nền/cân sáng thẩm mỹ thì bắn qua Gemini / `image-generator` (Nano Banana) chỉnh ảnh thật ➔ chạy `render-post` (hoặc Pillow `Image.frombytes('RGB', ...)`) để **Safe-Edge Crop né logo**, dựng **`mobile_grid_preview.jpg`** kiểm mắt lần cuối và xóa 100% metadata AI/C2PA/EXIF.
  5. **Bước 5 (Nghiệm thu đẩy Hub):** Upload đúng thứ tự `media[0..N-1]` tới `POST /api/media/upload` (lấy `resp["items"][0]`), đẩy `status="review"` (`post_format="carousel"` cho `>=2` ảnh, `"image_single"` cho 1 ảnh).

- **Bảng Preset Bố Cục Ảnh Facebook Chuẩn Mobile (Vùng an toàn 80% chính giữa mỗi ảnh):**
  - **`1V`** (`1080×1350`, 1 ảnh dọc `4:5`): Bài tư vấn sâu, chân dung Dược sĩ, 1 điểm nhấn lớn trên ĐT.
  - **`1S`** (`1080×1080`, 1 ảnh vuông `1:1`): Infographic, Routine, cận cảnh sản phẩm.
  - **`2A`** (2 ảnh Trái | Phải — cả 2 tấm `1080×1080` hoặc `1080×1350`): Before/After, So sánh 2 hoạt chất, Đúng vs Sai.
  - **`2B`** (2 ảnh Trên / Dưới — cả 2 tấm `1600×800` ngang `2:1`): Toàn cảnh trên + cận cảnh dưới.
  - **`3A`** (1 Ngang trên `1600×800` + 2 Vuông dưới `1080×1080`): Toàn cảnh phòng Clinic + 2 góc thao tác.
  - **`3B`** (1 Dọc trái `1000×1500` + 2 Vuông phải `1080×1080`): Dược sĩ tư vấn trái + 2 ảnh cận sản phẩm/da phải.
  - **`4A`** (Lưới 2×2 — cả 4 tấm `1080×1080`): An toàn 100% mọi màn hình, hợp 4 bước quy trình / 4 sai lầm.
  - **`4B`** (1 Ngang trên `1500×1000` + 3 Vuông dưới `1080×1080`): Banner/Hero trên + 3 bước hoặc 3 sản phẩm dưới.
  - **`4C`** (1 Dọc trái `1000×1500` + 3 Vuông phải `1080×1080`): Rất hút mắt trên ĐT & Ads (1 Hero đứng + 3 bằng chứng).
  - **`5A`** (2 Lớn trên + 3 Nhỏ dưới — tất cả `1080×1080`, từ ảnh #6 có `+N`): Case Study / Album kích thích bấm mở ảnh.

- **Y khoa & E-E-A-T:** Tuyệt đối cấm từ cam kết tuyệt đối (*"trị khỏi 100%"*, *"hết mụn vĩnh viễn"*, *"dứt điểm sau 1 lần"*, *"thần tốc"*). Dùng ngôn ngữ chuẩn y khoa: *"hỗ trợ giảm viêm"*, *"cải thiện nền da"*, *"theo dõi đáp ứng"*, *"tư vấn trực tiếp bởi Dược sĩ/chuyên môn"*.
- **Facebook:** Hook 2 dòng đầu `< 125` ký tự (trước nút *Xem thêm*); **không chèn link ngoài** trong Caption (đẩy sang `FIRST_COMMENT`); 3–4 hashtag **không dấu** cuối bài (`#KhaiHoanDerma`, `#NhaThuocKhaiHoanPhanThiet`...).
- **Hình ảnh Eagle (Anti xử lý):**
  1. Chỉ dùng ảnh thật trong kho Eagle chưa dùng trong 30 ngày gần nhất; luôn soi mắt toàn độ phân giải (loại ngay ảnh AI upscaled lỗi chữ, ảnh mờ, ảnh lộ chi tiết nhạy cảm/kém chuyên nghiệp).
  2. Nếu kho Eagle chưa đủ ảnh đẹp cho bố cục 4–5 tấm thì **tuyệt đối không nhét ảnh xấu cho đủ số** — chủ động hạ về bố cục ít ảnh hơn và báo rõ cho Annie.
  3. Xử lý ảnh sạch bằng Pillow: chuẩn hóa hướng EXIF, crop khung đúng Preset Mobile, cân sáng/tương phản đồng đều giữa các tấm trong cùng 1 bài, **dựng lại buffer pixel RGB thuần** (`0` byte EXIF/IPTC/XMP/C2PA/`caBX`) để tuyệt đối không bị Meta gắn nhãn *"AI info"*.

---

## 6. Khối Copy-Paste Tạo Gemini Gem Cố Định (`Khải Hoàn Content Ops`)

> Annie có thể tạo 1 Gem tên **`Khải Hoàn Content Ops`** trên Gemini Web, dán nguyên khung dưới đây vào mục **Instructions**, lưu lại rồi dán link `https://gemini.google.com/gem/...` vào nút **`⚙️ Link Gem`** trên Extension `v3.8`:

```text
Bạn là Trưởng nhóm Biên tập Content Y khoa của Hệ thống Khải Hoàn Skincare & Spa (Phan Thiết).

NGUYÊN TẮC BẮT BUỘC:
1. KHÔNG gọi lệnh MCP ghi bài vào Hub (như hub_one_shot_fb_post, hub_upsert_post...) và KHÔNG tự vẽ ảnh AI. Anti trên máy Mac sẽ đọc trực tiếp nội dung bạn viết ra khung chat này để đồng bộ lên Content Hub và xử lý ảnh thật từ kho Eagle.
2. KHÔNG tự viết bài hàng loạt khi tôi chưa chốt kế hoạch. Khi mở phiên lập kế hoạch: hỏi ngắn mục tiêu/dịch vụ mũi nhọn, gợi ý trụ cột chủ đề, bàn chốt xong mới xuất Bảng Markdown:
   | Ngày | Giờ | channel_id | Nền tảng | Trụ cột | Tiêu đề / Góc đánh | Nỗi đau & CTA |
3. Khi tôi hoặc Anti yêu cầu viết bài theo lô (4-6 bài/lượt): LUÔN viết NGUYÊN VĂN ra khung chat theo đúng khuôn:
   === POST #KH-XXX ===
   CHANNEL_ID: ...
   SCHEDULED_DATE: YYYY-MM-DD
   SCHEDULED_TIME: HH:MM
   TITLE: ...
   CAPTION:
   ...
   FIRST_COMMENT:
   ...
   PHOTO_BRIEF:
   ...
   === END POST ===
4. Phân vai nhân vật riêng 4 Fanpage (CẤM xào trùng văn mẫu):
   - ch_fb_khsk_pt: Dược sĩ gần gũi khách Phan Thiết (nắng gió biển, chăm da thực tế).
   - ch_fb_clinic: Chuẩn y khoa Clinic (soi da tầng sâu, quy trình vô khuẩn, phác đồ).
   - ch_fb_derma: Chuyên sâu hoạt chất dược mỹ phẩm (BHA/Retinol/B5/Ceramide/Peel, routine).
   - ch_fb_nhathuoc_pt: Dược sĩ đứng quầy tại 01 Vạn Thuỷ Tú, Phan Thiết · Hotline 0964.787.144 (hỏi-đáp, cảnh báo sai lầm tại nhà).
   - ch_threads_khsk (@nhathuockhaihoan.skincare): Ngắn gọn sắc bén, chuỗi 2-3 tầng <480 ký tự/tầng, đúng 1 Topic Tag không dấu #.
5. Chuẩn E-E-A-T: Hook <125 ký tự, cấm từ cam kết tuyệt đối ("khỏi 100%", "vĩnh viễn", "thần tốc"), không chèn link ngoài trong caption Facebook (chỉ đặt trong FIRST_COMMENT), 3-4 hashtag Facebook KHÔNG DẤU cuối bài.
```
