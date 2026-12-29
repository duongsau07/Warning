# Hướng dẫn Triển khai Toàn bộ: Web App, Mobile App (PWA) & GEE App

Dự án hỗ trợ triển khai đồng thời cả **3 nền tảng** từ cùng một mã nguồn:

---

## 1. Triển khai Web App + Mobile App lên Internet (HTTPS)

### Lựa chọn A — Google Cloud Run (Khuyến nghị, cùng dự án `warning-519209`)
1. Cài [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) và đăng nhập: `gcloud auth login`.
2. Đảm bảo có tệp `service-account-key.json` ở thư mục gốc dự án.
3. Chạy 1 lệnh duy nhất:
   ```powershell
   .\deploy_cloud_run.ps1
   ```
   Cloud Run tự động build [Dockerfile](../Dockerfile) và cấp ngay link `https://dalat-wildfire-warning-xxxx-as.a.run.app` có HTTPS chuẩn.

### Lựa chọn B — Render.com (Miễn phí, nối GitHub)
1. Đẩy kho mã nguồn lên GitHub.
2. Tạo 1 cơ sở dữ liệu PostgreSQL miễn phí trên [Supabase](https://supabase.com) hoặc [Neon](https://neon.tech) và sao chép chuỗi `DATABASE_URL` (`postgresql://...`).
3. Vào [render.com](https://render.com) → **New → Blueprint** → chọn repo (tự đọc [render.yaml](../render.yaml)).
4. Điền các biến môi trường `DATABASE_URL`, `GEE_PROJECT_ID`, `GEE_SERVICE_ACCOUNT_EMAIL`, `GEE_SERVICE_ACCOUNT_JSON`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
   *(Khi chạy cục bộ không điền `DATABASE_URL`, hệ thống tự dùng SQLite tại `data/wildfire.db`.)*

### Lựa chọn C — Máy chủ riêng / VPS bằng Docker Compose
```powershell
docker compose up -d --build
```

---

## 2. Cài đặt App trên Điện thoại (Android & iOS)
Ứng dụng đã tích hợp đầy đủ **PWA (`manifest.webmanifest` + Service Worker `sw.js` + GPS định vị kiểm lâm)**:
- **Android (Chrome):** Mở đường link HTTPS của Web App → bấm nút **Cài App** ngay trên thanh công cụ (hoặc menu `⋮` → *Cài đặt ứng dụng / Thêm vào màn hình chính*).
- **iPhone / iPad (Safari):** Mở đường link HTTPS → bấm nút **Chia sẻ (Share)** → chọn **Thêm vào màn hình chính (Add to Home Screen)**.
- Sau khi cài, App chạy toàn màn hình như ứng dụng gốc, có nút **📍 Vị trí GPS của tôi** để kiểm lâm bấm định vị đúng tiểu khu đang tuần tra và xem được bản dự báo cache gần nhất kể cả khi vào vùng rừng yếu sóng.

---

## 3. Xuất bản Google Earth Engine App (`*.users.earthengine.app`)
1. Mở tệp độc lập [gee_scripts/DEPLOY_SINGLE_FILE_GEE_APP.js](../gee_scripts/DEPLOY_SINGLE_FILE_GEE_APP.js) và sao chép toàn bộ nội dung.
2. Truy cập [code.earthengine.google.com](https://code.earthengine.google.com/) (chọn Cloud Project `warning-519209`).
3. Dán vào cửa sổ Script → bấm **Run** để kiểm tra bản đồ thật.
4. Bấm **Apps → New App** → đặt tên `dalat-wildfire-warning` → chọn quyền *Anyone can view* → **Publish**.

---

## 4. Huấn luyện lại Random Forest bằng dữ liệu cháy thật
- **Lấy trực tiếp điểm cháy thật trên GEE (Lâm Đồng 2022–2025):**
  ```powershell
  .\backend\.venv\Scripts\python.exe -m wildfire.train_real_rf --source gee --years 2022 2023 2024 2025 --train-max-year 2024
  ```
- **Hoặc nạp file CSV tải từ NASA FIRMS Archive:**
  ```powershell
  .\backend\.venv\Scripts\python.exe -m wildfire.train_real_rf --source csv --firms-csv .\du_lieu_firms.csv --train-max-year 2024
  ```
Mô hình sau khi huấn luyện được lưu tại `data/models/rf_model.joblib` và tự động kích hoạt khi khởi động lại Web/API.
