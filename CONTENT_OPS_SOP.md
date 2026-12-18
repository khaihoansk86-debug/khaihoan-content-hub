# Khải Hoàn Content Ops — SOP Vận Hành Scale (Anti + Gemini Web + Hub + Eagle)

> **File nguồn chuẩn duy nhất (Single Source of Truth).**  
> Dùng chung cho: **Anti (Mac)** · **Gemini Web / Gemini Gem** · **Chrome Extension `v3.8+`** · **Content Hub (`https://hub.khaihoanderma.com/`)**.

---

## 1. Phân vai 3 bên (Nguyên tắc cốt lõi để Scale)

| Vai trò | Phụ trách chính | TUYỆT ĐỐI KHÔNG LÀM |
|---|---|---|
| **Annie (Tổng biên tập)** | 1. Họp chốt **Kế hoạch tháng/tuần** trên Gemini Web.<br>2. Mở **Hub** đọc duyệt bài kèm ảnh thật & chốt đăng/hẹn giờ. | Không phải tự điền tay từng bài vào Hub, không phải tự mò ảnh Eagle, không phải bấm `Luôn cho phép` nhiều lần. |
| **Gemini Web (Não chiến lược & Biên tập)** | 1. Thảo luận 2 chiều về trend, dịch vụ mũi nhọn, văn phong với Annie.<br>2. Xuất **Bảng Kế hoạch tháng** & **Toàn văn bài viết** rõ ràng ngay trên màn hình chat theo khuôn chuẩn. | **KHÔNG tự gọi MCP write tool** (`hub_one_shot_*`, `hub_upsert_post`...) để tránh popup `Luôn cho phép` và tránh giấu chữ trong hộp lệnh; **KHÔNG tự vẽ ảnh AI**; **KHÔNG tự viết ào** khi Annie chưa chốt kế hoạch. |
| **Anti (Mac Orchestrator & Media Pipeline)** | 1. Gom dữ liệu thật từ Hub + kho **20.700+ ảnh thật Eagle** dẫn vào Gemini Web.<br>2. Đọc trọn vẹn kế hoạch/bài từ tab Gemini Web (`read_gemini_response`) đẩy lên Hub.<br>3. Lọc ảnh thật Eagle (chống trùng 30 ngày), soi mắt từng pixel, xử lý ảnh (`4:5`/`1:1`, cân sáng, xóa 100% metadata AI/EXIF) và gắn song song lên Hub.<br>4. Bắn đăng / hẹn giờ hàng loạt qua **Meta Graph API**. | Không bịa ảnh/link, không dùng ảnh AI lỗi chữ hoặc chi tiết nhạy cảm, không đăng mù khi chưa kiểm tra trạng thái. |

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

## 5. Bộ Luật Nội Dung E-E-A-T & Chuẩn Hình Ảnh Bắt Buộc

- **Y khoa & E-E-A-T:** Tuyệt đối cấm từ cam kết tuyệt đối (*"trị khỏi 100%"*, *"hết mụn vĩnh viễn"*, *"dứt điểm sau 1 lần"*, *"thần tốc"*). Dùng ngôn ngữ chuẩn y khoa: *"hỗ trợ giảm viêm"*, *"cải thiện nền da"*, *"theo dõi đáp ứng"*, *"tư vấn trực tiếp bởi Dược sĩ/chuyên môn"*.
- **Facebook:** Hook 2 dòng đầu `< 125` ký tự (trước nút *Xem thêm*); **không chèn link ngoài** trong Caption (đẩy sang `FIRST_COMMENT`); 3–4 hashtag **không dấu** cuối bài (`#KhaiHoanDerma`, `#NhaThuocKhaiHoanPhanThiet`...).
- **Hình ảnh Eagle (Anti xử lý):**
  1. Chỉ dùng ảnh thật trong kho Eagle chưa dùng trong 30 ngày gần nhất; luôn soi mắt toàn độ phân giải (loại ngay ảnh AI upscaled lỗi chữ, ảnh mờ, ảnh lộ chi tiết nhạy cảm/kém chuyên nghiệp).
  2. Tỷ lệ tối ưu Facebook: **`4:5` (`1080×1350`)** cho ảnh dọc phòng khám/dược sĩ/sản phẩm, **`1:1` (`1080×1080`)** cho infographic/routine.
  3. Xử lý ảnh sạch bằng Pillow: chuẩn hóa hướng EXIF, crop khung đẹp, cân sáng/tương phản nhẹ tự nhiên, **dựng lại buffer pixel RGB thuần** (`0` byte EXIF/IPTC/XMP/C2PA/`caBX`) để tuyệt đối không bị Meta gắn nhãn *"AI info"*.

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
