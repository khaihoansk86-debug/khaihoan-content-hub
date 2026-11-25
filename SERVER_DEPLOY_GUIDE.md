# Hướng Dẫn Cài Đặt Content Hub Chạy 24/7 Trên Server & Extension Mac

## 1. Kéo mã nguồn từ Git lên Server (Lần đầu & Cập nhật)

### Trên Linux / Ubuntu Server
```bash
sudo git clone https://github.com/khaihoansk86-debug/khaihoan-content-hub.git /opt/content_hub_mac
cd /opt/content_hub_mac
pip3 install -r requirements.txt
cp .env.example .env
# Sửa .env nếu cần đổi mật khẩu admin khởi tạo lần đầu
sudo cp deploy/content-hub.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now content-hub
sudo systemctl status content-hub
```

Cập nhật phiên bản mới sau này (dữ liệu `.sqlite`, `uploads/`, `.env` được giữ nguyên nhờ `.gitignore`):
```bash
cd /opt/content_hub_mac && git pull && sudo systemctl restart content-hub
```

### Trên Windows Server / PC Windows
```powershell
git clone https://github.com/khaihoansk86-debug/khaihoan-content-hub.git C:\content-hub
cd C:\content-hub
pip install -r requirements.txt
copy .env.example .env
```
Sau đó nhấp chuột phải vào `deploy/install_windows_autostart.bat` → **Run as Administrator**, và mở Firewall cổng `8896`:
```powershell
netsh advfirewall firewall add rule name="Content Hub 8896" dir=in action=allow protocol=TCP localport=8896
```

---

## 2. Mở truy cập từ xa (Khuyên dùng)
* **LAN nội bộ:** `http://<IP-LAN-Server>:8896/`
* **Tailscale (Nhanh, miễn phí):** `http://<IP-Tailscale>:8896/`
* **Cloudflare Tunnel / Nginx HTTPS (Tốt nhất cho nhân sự từ xa & ChatGPT MCP):** trỏ tên miền (vd `https://hub.khaihoan.vn`) về `http://127.0.0.1:8896`.

---

## 3. Bảo mật ngay lần đầu mở Server
1. Đăng nhập tài khoản mặc định `admin` / `admin123`.
2. Bấm biểu tượng **chìa khóa** ở góc dưới bên trái → **đổi mật khẩu Admin ngay**.
3. Vào **Quản trị nhân sự** tạo tài khoản & phân quyền cho Content, IT, Ads.

---

## 4. Cài Chrome Extension trên máy Mac & Kết nối MCP (Anti / GPT)
1. Mở trình duyệt trên máy Mac bằng **đúng địa chỉ Server thật** (LAN / Tailscale / `https://...`).
2. Ở góc dưới sidebar bên trái, bấm **`Tải Extension & File MCP`**:
   * Tải **`ContentHub_Chrome_Extension.zip`** (tự nhúng sẵn địa chỉ Server của bạn + hỗ trợ FB, IG, Threads `.com`/`.net`, TikTok).
   * Giải nén ZIP → trên mỗi Chrome Profile vào `chrome://extensions/` → bật **Developer mode** → **Load unpacked** → mở SidePanel đăng nhập & chọn đúng Tiệm gắn với Profile đó.
   * Tải **`content-hub-mcp.json`** (hoặc copy JSON có sẵn `/mcp` + Bearer Token) để gắn vào **Antigravity** hoặc **ChatGPT**.
