# Ứng dụng Cảnh báo Sớm Nguy cơ Cháy rừng — Đà Lạt, Lâm Đồng

Hệ thống web và pipeline **Google Earth Engine** chấm điểm nguy cơ cháy rừng trên **ô lưới 500 m** (có thể gộp theo 16 xã/phường & tiểu khu rừng TP. Đà Lạt), dự báo trước **1–3 ngày** kết hợp mô hình nền **Nesterov** và học máy **Random Forest (chế độ xác suất)**.

> **Tuyên bố phạm vi:** Ứng dụng dự báo *điều kiện dễ cháy*, không khẳng định nơi nào chắc chắn xảy ra cháy và không thay thế cảnh báo chính thức của Cục Kiểm lâm / Chi cục Kiểm lâm tỉnh Lâm Đồng.

---

## Cấu trúc dự án

```text
dalat-wildfire-warning/
├── gee_scripts/                 # 6 script chạy trực tiếp trên Google Earth Engine Code Editor & GEE App
│   ├── 00_config.js             # Cấu hình ROI, dataset IDs, bảng ngưỡng Nesterov 5 cấp
│   ├── 01_roi_and_forest_mask.js# Ranh giới Đà Lạt & mặt nạ rừng ESA WorldCover v200
│   ├── 02_features_500m.js      # Sentinel-2 + Cloud Score+, ERA5-Land, GFS 06 UTC + SRTM lapse-rate
│   ├── 03_nesterov_baseline.js  # Chỉ số Nesterov P = Σ T × (T − Td) & đối chiếu VIIRS NOAA-20
│   ├── 04_random_forest_ml.js   # Mẫu cháy/không cháy 1:3, smileRandomForest PROBABILITY, Temporal Split
│   └── 05_gee_app.js            # GEE App hoàn chỉnh (bản đồ 5 cấp, inspector, tuổi dữ liệu)
├── backend/                     # Python API + Pipeline GEE + ML + Cảnh báo Telegram/Email
│   └── src/wildfire/
│       ├── config.py            # 16 xã/phường Đà Lạt, mã dữ liệu GEE, ngưỡng gốc & biến thể VN
│       ├── nesterov.py          # Tính Nesterov, hiệu chỉnh độ cao SRTM, xử lý NO_DATA an toàn
│       ├── firms_loader.py      # Đọc/lọc CSV lịch sử điểm cháy NASA FIRMS (loại MODIS Terra sau 1/12/2026)
│       ├── ml_model.py          # Huấn luyện & đối chiếu Random Forest vs Nesterov theo năm & theo vùng
│       ├── gee_pipeline.py      # Gọi earthengine-api trực tiếp + chế độ DEMO minh bạch khi chưa có khóa
│       ├── alerts.py            # Gửi thông báo Telegram & Email khi có vùng >= Cấp IV
│       ├── daily_job.py         # CLI chạy tự động hằng ngày (GitHub Actions / Cloud Scheduler)
│       └── api.py               # FastAPI server cho ứng dụng web
├── frontend/                    # Ứng dụng Web React + TypeScript + Vite + Leaflet
├── tests/                       # Bộ kiểm thử tự động pytest (công thức, ML, cảnh báo, kịch bản sự cố)
├── .github/workflows/           # GitHub Actions chạy dự báo tự động lúc 13:30 ICT hằng ngày
└── docs/                        # Hướng dẫn GEE, biên bản trao đổi Kiểm lâm & tài liệu bàn giao
```

## Chạy nhanh trên máy cục bộ

### 1. Khởi chạy Backend (FastAPI + Pipeline Python)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .
uvicorn wildfire.api:app --reload --port 8000
```

### 2. Khởi chạy Frontend (Ứng dụng Web bản đồ tương tác)
```powershell
cd frontend
npm install
npm run dev
```
Mở trình duyệt tại `http://localhost:5173`. (Nếu đã chạy `npm run build`, FastAPI sẽ phục vụ thẳng bản web tại `http://localhost:8000`.)

### 3. Chạy tác vụ dự báo hằng ngày bằng dòng lệnh
```powershell
python -m wildfire.daily_job --days 0 1 2 3
```
Thêm `--send-alerts` sau khi cấu hình Telegram/SMTP trong `.env` để gửi cảnh báo thật khi có vùng từ **Cấp IV** trở lên.

### 4. Chạy bộ kiểm thử tự động
```powershell
pytest -v
```

## Tài liệu chi tiết
- [Hướng dẫn đăng ký Google Cloud, Earth Engine & GitHub Actions](docs/SETUP_GEE.md)
- [Biên bản trao đổi & hiệu chỉnh ngưỡng với Chi cục Kiểm lâm](docs/FORESTRY_CHECKLIST.md)
- [Hướng dẫn vận hành & báo cáo bàn giao](docs/HANDOVER_GUIDE.md)
