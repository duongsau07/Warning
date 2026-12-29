// ============================================================================
// 00_config.js - Cấu hình dùng chung cho Đà Lạt, Lâm Đồng trên Google Earth Engine
// Lưu ý: Không sử dụng MODIS Terra vì vệ tinh Terra đã ngừng quan sát từ 01/12/2026.
// ============================================================================

var CONFIG = {
  // Khung ranh giới TP. Đà Lạt (có thể thay bằng FeatureCollection chính thức của Chi cục Kiểm lâm)
  // Asset ranh giới khuyến nghị: 'projects/<YOUR_PROJECT>/assets/dalat_boundary'
  CUSTOM_ROI_ASSET: null,
  CUSTOM_FOREST_ASSET: null,

  // Bounding box TP. Đà Lạt (12 phường & 4 xã: Xuân Thọ, Xuân Trường, Trạm Hành, Tà Nung)
  BBOX: [108.32, 11.80, 108.61, 12.03],
  CENTER: { lon: 108.4583, lat: 11.9404, zoom: 11 },

  // Đơn vị cảnh báo chuẩn: ô lưới 500 m
  SCALE_M: 500,

  // Mã bộ dữ liệu chính thức trên Earth Engine Data Catalog
  DATASETS: {
    S2_SR: 'COPERNICUS/S2_SR_HARMONIZED',
    CLOUD_SCORE_PLUS: 'GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED',
    ERA5_LAND_HOURLY: 'ECMWF/ERA5_LAND/HOURLY',
    GFS: 'NOAA/GFS0P25',
    CHIRPS: 'UCSB-CHG/CHIRPS/DAILY',
    SRTM: 'USGS/SRTMGL1_003',
    WORLDCOVER: 'ESA/WorldCover/v200',
    VIIRS_NOAA20: 'NASA/LANCE/NOAA20_VIIRS/C2'
  },

  // Tham số lọc mây Cloud Score+ (0..1; >= 0.60 là chuẩn khuyến nghị)
  CLOUD_SCORE_BAND: 'cs_cdf',
  CLOUD_SCORE_THRESHOLD: 0.60,
  S2_COMPOSITE_DAYS: 15,

  // Thời tiết lúc 13:00 giờ Việt Nam (ICT = UTC+7) => 06:00 UTC
  LOCAL_13H_UTC: 6,

  // Hệ số giảm nhiệt độ theo độ cao (lapse rate chuẩn °C/m) để nội suy GFS/ERA5 về 500 m
  LAPSE_RATE_C_PER_M: -0.0065,

  // Ngưỡng Nesterov chuẩn (cần xác nhận với Chi cục Kiểm lâm Lâm Đồng cho biến thể VN)
  NESTEROV: {
    RAIN_RESET_MM: 3.0,        // Đặt lại P = 0 khi mưa ngày >= 3 mm (biến thể VN thường dùng 5 mm)
    LOOKBACK_DAYS: 45,         // Số ngày cộng dồn tối đa trong mùa khô
    THRESHOLDS: [300, 1000, 4000, 10000], // I: <=300, II: 301-1000, III: 1001-4000, IV: 4001-10000, V: >10000
    PALETTE: ['#2E7D32', '#9CCC65', '#FBC02D', '#F57C00', '#C62828'],
    LABELS: [
      'Cấp I - Thấp (≤ 300)',
      'Cấp II - Trung bình (301–1.000)',
      'Cấp III - Cao (1.001–4.000)',
      'Cấp IV - Nguy hiểm (4.001–10.000)',
      'Cấp V - Cực kỳ nguy hiểm (> 10.000)'
    ]
  }
};

exports.CONFIG = CONFIG;
