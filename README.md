# Content Hub macOS (Real Chrome SidePanel + Notion-like Calendar + MCP Anti ↔ GPT)

Hệ thống điều hành Content toàn diện chạy cục bộ trên macOS dành cho quản lý hàng chục Page/Tiệm Facebook, Instagram, Threads.

---

## 1. Ba Thành Phần Trọng Tâm

1. **Bảng Lập Kế Hoạch Chuẩn Notion (Lịch Tháng / Kanban / Bảng) (`http://127.0.0.1:8896/`):**
   * Hiển thị dạng **Calendar Grid** theo tháng/tuần/ngày, gắn nhãn nền tảng (FB/IG/Threads), trạng thái (idea, draft, review, approved, filled, posted) và thumbnail ảnh trực tiếp từ ổ cứng Eagle.
   * Kết nối luồng **Realtime SSE (`/api/events`)** — hễ Anti hay GPT sửa bài là giao diện tự nhảy cập nhật tức thì 0ms, không cần F5.

2. **Cổng MCP Streamable HTTP (`http://127.0.0.1:8896/mcp`):**
   * Cung cấp **12 MCP Tools** chuẩn MCP SDK 2.0.
   * Dùng chung đồng thời cho cả **Antigravity Desktop** và **ChatGPT Desktop / Claude Desktop** cùng kết nối làm việc.
   * Tích hợp hộp thư phối hợp realtime: `agent_post_message` và `agent_read_messages`.

3. **Chrome Native SidePanel (`content_hub_mac/chrome_sidepanel/`):**
   * Thanh bảng trượt gắn liền trong chính Google Chrome thật của máy Mac.
   * **Chuyển Profile siêu tốc:** Bấm chọn tiệm trên SidePanel là macOS tự kích hoạt cửa sổ Chrome Profile tiệm đó.
   * **Dải ảnh Eagle:** Quét và hiển thị ảnh chưa đăng trực tiếp từ Eagle (`localhost:41595`).
   * **Bơm bài 1 chạm (`⚡ ĐỔ VÀO Ô ĐĂNG BÀI`):** Tự nạp file ảnh Eagle vào form và gõ caption vào ô soạn thảo Facebook/IG/Threads trong tab đang mở mà không cần dùng Selenium/Playwright hay mở Finder.

---

## 2. Khởi Động Nhanh Trên macOS

1. **Khởi động Local Hub & MCP:**
   ```bash
   cd content_hub_mac
   chmod +x Start_Content_Hub.command
   ./Start_Content_Hub.command
   ```
   *(Hoặc double-click trực tiếp file `Start_Content_Hub.command`)*

2. **Cài SidePanel vào Google Chrome:**
   * Mở Chrome $\rightarrow$ vào `chrome://extensions/` $\rightarrow$ bật *Developer mode*.
   * Bấm *Load unpacked* $\rightarrow$ chọn thư mục `content_hub_mac/chrome_sidepanel`.
   * Ghim icon lên thanh công cụ và bấm mở thanh SidePanel bên cạnh tab Facebook/IG/Threads.

3. **Kết nối Antigravity & GPT:**
   * Trong file cấu hình MCP của Antigravity (hoặc GPT Desktop), thêm:
   ```json
   {
     "mcpServers": {
       "content-hub-mac": {
         "url": "http://127.0.0.1:8896/mcp"
       }
     }
   }
   ```
   *(File `.mcp.json` đã có sẵn tại thư mục `content_hub_mac/`)*

---

## 3. Các Lệnh Tự Động Hóa Qua Chat Của Agent

Khi chat với Antigravity hoặc GPT, bạn có thể ra các lệnh như:
* *"Báo cáo kế hoạch sáng nay cho tất cả các tiệm (`hub_morning_brief`)"*
* *"Quét 10 ảnh chưa đăng của Tiệm A từ kho Eagle (`hub_eagle_fetch_images`)"*
* *"Viết caption Threads hài hước cho ảnh này rồi lên lịch ngày mai lúc 11:30 (`hub_upsert_post`)"*
* *"Nhắn cho GPT kiểm tra lại tiêu đề bài này (`agent_post_message`)"*
