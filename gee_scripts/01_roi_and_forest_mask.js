// ============================================================================
// 01_roi_and_forest_mask.js - Giai đoạn 1: Ranh giới Đà Lạt & Mặt nạ rừng
// Chạy trên Google Earth Engine Code Editor để kiểm tra và Export Asset.
// ============================================================================

var cfg = require('users/YOUR_USERNAME/dalat-wildfire:00_config.js').CONFIG;

/**
 * Lấy ranh giới TP. Đà Lạt: ưu tiên Asset kiểm lâm/địa chính nếu có,
 * nếu chưa có dùng ranh giới hành chính FAO GAUL hoặc bounding box.
 */
function getDalatROI() {
  if (cfg.CUSTOM_ROI_ASSET) {
    return ee.FeatureCollection(cfg.CUSTOM_ROI_ASSET).geometry();
  }
  var gaul2 = ee.FeatureCollection('FAO/GAUL/2015/level2')
    .filter(ee.Filter.eq('ADM0_NAME', 'Viet Nam'))
    .filter(ee.Filter.eq('ADM1_NAME', 'Lam Dong'))
    .filter(ee.Filter.stringContains('ADM2_NAME', 'Da Lat'));

  var fallbackRect = ee.Geometry.Rectangle(cfg.BBOX);
  return ee.Geometry(ee.Algorithms.If(gaul2.size().gt(0), gaul2.geometry(), fallbackRect));
}

/**
 * Tạo mặt nạ rừng từ ESA WorldCover v200 (lớp 10 = Tree cover).
 * Kết hợp lớp 20 (Shrubland) tùy chọn nếu muốn theo dõi trảng cỏ/cây bụi giáp rừng.
 */
function getForestMask(roi, includeShrubland) {
  if (cfg.CUSTOM_FOREST_ASSET) {
    return ee.Image(cfg.CUSTOM_FOREST_ASSET).gt(0).clip(roi).rename('forest_mask');
  }
  var wc = ee.ImageCollection(cfg.DATASETS.WORLDCOVER).first().select('Map').clip(roi);
  var forest = includeShrubland ? wc.eq(10).or(wc.eq(20)) : wc.eq(10);
  return forest.selfMask().rename('forest_mask');
}

// --- Chạy kiểm tra trực quan khi mở script độc lập ---
var roi = getDalatROI();
var forestMask = getForestMask(roi, false);
var forest500m = forestMask
  .unmask(0)
  .reduceResolution({ reducer: ee.Reducer.mean(), maxPixels: 1024 })
  .reproject({ crs: 'EPSG:4326', scale: cfg.SCALE_M })
  .gte(0.25) // Ô 500 m có ít nhất 25% diện tích che phủ rừng
  .selfMask()
  .rename('forest_500m');

Map.setCenter(cfg.CENTER.lon, cfg.CENTER.lat, cfg.CENTER.zoom);
Map.addLayer(roi, { color: 'cyan' }, 'Ranh giới Đà Lạt', true, 0.4);
Map.addLayer(forestMask, { palette: ['#1B5E20'] }, 'Mặt nạ rừng 10m (WorldCover v200)', false);
Map.addLayer(forest500m, { palette: ['#2E7D32'] }, 'Lưới rừng 500m (>=25% rừng)', true, 0.7);

// Export Asset dùng chung cho toàn nhóm (chạy 1 lần trong Giai đoạn 1)
Export.image.toAsset({
  image: forest500m.unmask(0).toByte(),
  description: 'Export_Dalat_Forest_Mask_500m',
  assetId: 'dalat_forest_mask_500m',
  region: roi,
  scale: cfg.SCALE_M,
  maxPixels: 1e9
});

exports.getDalatROI = getDalatROI;
exports.getForestMask = getForestMask;
