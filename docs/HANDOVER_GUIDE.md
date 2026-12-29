# Hướng dẫn Vận hành & Báo cáo Bàn giao (Giai đoạn 6)

## 1. Quy trình vận hành hằng ngày (Mùa khô: Tháng 12 – Tháng 4)
1. **13:30 ICT mỗi ngày:** GitHub Actions (`daily_forecast.yml`) tự động chạy `python -m wildfire.daily_job --days 0 1 2 3 --send-alerts`.
2. Hệ thống cập nhật dữ liệu mới nhất từ GFS 0.25° (dự báo 1–3 ngày lúc 13h), Sentinel-2 + Cloud Score+ (tổng hợp 10–15 ngày trước ngày dự báo), CHIRPS/ERA5-Land và điểm nhiệt VIIRS NOAA-20.
3. Nếu bất kỳ xã/phường/tiểu khu nào đạt từ **Cấp IV** trở lên cho ngày D+1, hệ thống tự động gửi tin nhắn Telegram và Email kèm vùng, cấp, ngày dự báo và liên kết bản đồ.

## 2. Xử lý sự cố & nguyên tắc không báo "an toàn" giả
Ứng dụng hỗ trợ 3 kịch bản kiểm thử ngay trên thanh công cụ web (và trong bộ test tự động `pytest`):
- **Mây dày che ảnh Sentinel-2 (`heavy_cloud`):** Ô lưới hiển thị rõ tuổi ảnh S2 (>14 ngày), đánh dấu trạng thái `DEGRADED`, không tự bịa giá trị NDMI.
- **Thiếu dữ liệu thời tiết GFS (`missing_weather`):** Tất cả ô lưới bị khuyết thời tiết chuyển sang màu xám **`NO_DATA` (Thiếu dữ liệu)**; hệ thống **tuyệt đối không** hạ về Cấp I ("Thấp / An toàn").
- **Mất kết nối Google Earth Engine (`gee_disconnected`):** Thanh cảnh báo đỏ xuất hiện ở đầu trang, báo rõ nguồn bị gián đoạn và ghi nhật ký lỗi trong `data/outputs/run_YYYY-MM-DD.log`.

## 3. Quy trình kiểm thử song song một mùa khô
1. Chạy song song ứng dụng cùng bản tin cấp dự báo của Chi cục Kiểm lâm trong trọn 1 mùa khô.
2. Đối chiếu nhật ký cảnh báo (`data/outputs/alert_log.jsonl`) với số vụ cháy thực tế và điểm cháy VIIRS đã xác minh.
3. Chỉ chuyển hẳn từ Nesterov sang Random Forest khi kết quả kiểm định theo năm mới (Temporal Split) cho thấy Random Forest có **Recall** và **AUC** vượt trội rõ rệt mà không làm tăng tỷ lệ báo nhầm (FAR).
