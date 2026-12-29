# Hướng dẫn Thiết lập Google Cloud, Earth Engine & Tự động hóa

## 1. Đăng ký Google Cloud & Earth Engine (Giai đoạn 1)
1. Tạo dự án mới trên [Google Cloud Console](https://console.cloud.google.com/) (ví dụ: `dalat-wildfire-warning`).
2. Bật **Earth Engine API** trong mục *APIs & Services → Library*.
3. Đăng ký dự án với Earth Engine tại [code.earthengine.google.com/register](https://code.earthengine.google.com/register) (chọn mục đích Nghiên cứu / Phi thương mại hoặc Thương mại tùy đơn vị).
4. Phân quyền thành viên nhóm (IAM Role: `Earth Engine Resource Writer` hoặc `Viewer`).

## 2. Chạy bộ script GEE App trên Code Editor
1. Mở [Google Earth Engine Code Editor](https://code.earthengine.google.com/).
2. Tạo kho script `dalat-wildfire` và dán lần lượt các tệp trong thư mục `gee_scripts/`:
   - `00_config.js`
   - `01_roi_and_forest_mask.js` → Chạy và bấm **Run** ở tab *Tasks* để xuất asset `dalat_forest_mask_500m`.
   - `02_features_500m.js`
   - `03_nesterov_baseline.js` → Chạy đối chiếu một mùa khô đã qua.
   - `04_random_forest_ml.js` → Cập nhật đường dẫn bảng mẫu FIRMS đã tải lên.
   - `05_gee_app.js` → Bấm **Apps → New App** để xuất bản đường link GEE App dùng ngay.
3. Thay `YOUR_USERNAME` trong câu lệnh `require(...)` bằng tên người dùng GEE của bạn.

## 3. Kết nối Python API lấy ảnh vệ tinh & dữ liệu GEE thật
Bạn có 2 cách xác thực:

### Cách A — Chạy nhanh trên máy cá nhân (OAuth)
```powershell
cd C:\Users\chinh\.gemini\antigravity\scratch\dalat-wildfire-warning
.\backend\.venv\Scripts\earthengine.exe authenticate
```
Sau đó tạo tệp `.env` từ `.env.example` với:
```env
WILDFIRE_DATA_MODE=gee
GEE_PROJECT_ID=dalat-wildfire-warning
```

### Cách B — Triển khai thực tế 24/7 (Service Account + GitHub Actions)
1. Trong Google Cloud Console → *IAM & Admin → Service Accounts* → Tạo `wildfire-bot`.
2. Cấp quyền `Earth Engine Resource Writer`.
3. Tạo khóa JSON và lưu cục bộ thành `service-account-key.json` (tệp này đã có trong `.gitignore`, **không** commit lên Git).
4. Sao chép `.env.example` thành `.env` và điền:
   ```env
   WILDFIRE_DATA_MODE=gee
   GEE_PROJECT_ID=dalat-wildfire-warning
   GEE_SERVICE_ACCOUNT_EMAIL=wildfire-bot@dalat-wildfire-warning.iam.gserviceaccount.com
   GEE_PRIVATE_KEY_PATH=./service-account-key.json
   # Tùy chọn: lấy thêm điểm cháy VIIRS NOAA-20 kèm chính xác giờ quan sát & FRP từ NASA FIRMS NRT API
   NASA_FIRMS_MAP_KEY=
   ```
5. Khi kết nối thành công ở chế độ `LIVE_GEE`, ứng dụng Web sẽ tự động kích hoạt:
   - Chuỗi chỉ số **Nesterov thật** tính từ **ERA5-Land + CHIRPS (30 ngày)** nối tiếp **GFS 0.25° (1–3 ngày, 06 UTC)**.
   - Điểm cháy **VIIRS NOAA-20 thật** từ NASA FIRMS API hoặc `NASA/LANCE/NOAA20_VIIRS/C2`.
   - 3 lớp **ảnh raster GEE thật** phủ trực tiếp lên bản đồ web: *Sentinel-2 RGB sạch mây*, *Bản đồ NDMI*, và *Raster Nesterov 500 m*.
   - **Cache định kỳ** (`data/outputs/cache/`) giúp web phản hồi < 50 ms và nút **Làm mới GEE** trên thanh công cụ.
6. Trên GitHub → *Settings → Secrets and variables → Actions*, thêm các secret:
   - `GEE_PROJECT_ID`, `GEE_SERVICE_ACCOUNT_EMAIL`, `GEE_SERVICE_ACCOUNT_JSON` (nội dung nguyên tệp JSON)
   - `NASA_FIRMS_MAP_KEY` (tùy chọn)
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
   - `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_FROM`, `ALERT_EMAIL_TO`
   - `PUBLIC_APP_URL`

## 4. Tải lịch sử điểm cháy NASA FIRMS
1. Truy cập [NASA FIRMS Archive Download](https://firms.modaps.eosdis.nasa.gov/download/).
2. Chọn nguồn **VIIRS NOAA-20 (375 m)** (không dựa vào MODIS Terra cho dữ liệu từ 01/12/2026 trở đi), khu vực tỉnh Lâm Đồng / Tây Nguyên, các mùa khô 2019–2025.
3. Dùng module `wildfire.firms_loader` để lọc điểm trong rừng, loại trùng lặp và xuất bảng đưa lên Earth Engine Asset.
