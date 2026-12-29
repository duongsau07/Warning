// ============================================================================
// 03_nesterov_baseline.js - Giai đoạn 3: Mô hình nền Nesterov (P = Σ T * (T - Td))
// - Cộng dồn hằng ngày từ sau trận mưa >= RAIN_RESET_MM gần nhất
// - Chia 5 cấp cảnh báo (I..V)
// - Đối chiếu với điểm cháy VIIRS NOAA-20 trong mùa khô Đà Lạt
// ============================================================================

var cfg = require('users/YOUR_USERNAME/dalat-wildfire:00_config.js').CONFIG;
var roiMod = require('users/YOUR_USERNAME/dalat-wildfire:01_roi_and_forest_mask.js');
var featMod = require('users/YOUR_USERNAME/dalat-wildfire:02_features_500m.js');

/**
 * Tính bản đồ chỉ số Nesterov P cho ngày targetDateStr bằng cách cộng dồn chuỗi ERA5 + CHIRPS
 * trong lookbackDays gần nhất. Nếu T <= 0 hoặc (T - Td) <= 0 thì đóng góp ngày đó = 0.
 */
function computeNesterovMap(roi, targetDateStr, rainResetMm, lookbackDays) {
  var endDate = ee.Date(targetDateStr);
  var nDays = lookbackDays || cfg.NESTEROV.LOOKBACK_DAYS;
  var resetMm = rainResetMm || cfg.NESTEROV.RAIN_RESET_MM;
  var srtm = ee.Image(cfg.DATASETS.SRTM).select('elevation').clip(roi);

  var dayOffsets = ee.List.sequence(nDays - 1, 0, -1);

  var initP = ee.Image.constant(0).toFloat().rename('nesterov_P').clip(roi);
  var finalP = dayOffsets.iterate(function(offset, accP) {
    accP = ee.Image(accP);
    var dStr = endDate.advance(ee.Number(offset).multiply(-1), 'day').format('YYYY-MM-dd');
    var daily = featMod.getEra5Daily13h(roi, dStr, srtm);

    var T = daily.select('T_13h_C');
    var Td = daily.select('Td_13h_C');
    var rain = daily.select('rain_mm');

    // Đóng góp hằng ngày: max(T, 0) * max(T - Td, 0)
    var dailyTerm = T.max(0).multiply(T.subtract(Td).max(0));
    var updated = accP.add(dailyTerm).where(rain.gte(resetMm), 0);
    return updated.rename('nesterov_P');
  }, initP);

  var pImg = ee.Image(finalP).rename('nesterov_P');

  // Chia 5 cấp theo ngưỡng gốc (hoặc ngưỡng địa phương trong CONFIG)
  var t = cfg.NESTEROV.THRESHOLDS;
  var riskClass = ee.Image.constant(1).toByte()
    .where(pImg.gt(t[0]).and(pImg.lte(t[1])), 2)
    .where(pImg.gt(t[1]).and(pImg.lte(t[2])), 3)
    .where(pImg.gt(t[2]).and(pImg.lte(t[3])), 4)
    .where(pImg.gt(t[3]), 5)
    .updateMask(pImg.mask()) // Không hiển thị cấp I "an toàn" giả khi pixel bị masked
    .rename('risk_level');

  return pImg.addBands(riskClass)
    .reproject({ crs: 'EPSG:4326', scale: cfg.SCALE_M })
    .clip(roi);
}

// --- Chạy đối chiếu một ngày cao điểm mùa khô (VD: 15/03/2025) ---
var TARGET_DATE = '2025-03-15';
var roi = roiMod.getDalatROI();
var forestMask = roiMod.getForestMask(roi, false);
var nesterov = computeNesterovMap(roi, TARGET_DATE, cfg.NESTEROV.RAIN_RESET_MM, 30)
  .updateMask(forestMask);

// Lấy điểm cháy VIIRS NOAA-20 trong 7 ngày xung quanh ngày kiểm chứng
var viirs = ee.ImageCollection(cfg.DATASETS.VIIRS_NOAA20)
  .filterBounds(roi)
  .filterDate(ee.Date(TARGET_DATE).advance(-3, 'day'), ee.Date(TARGET_DATE).advance(4, 'day'))
  .select('FireMask')
  .max()
  .gte(7) // 7: low, 8: nominal, 9: high confidence fire
  .selfMask()
  .clip(roi);

Map.setCenter(cfg.CENTER.lon, cfg.CENTER.lat, cfg.CENTER.zoom);
Map.addLayer(
  nesterov.select('risk_level'),
  { min: 1, max: 5, palette: cfg.NESTEROV.PALETTE },
  'Cấp nguy cơ Nesterov (' + TARGET_DATE + ')'
);
Map.addLayer(viirs, { palette: ['#FF1744'] }, 'Điểm cháy VIIRS NOAA-20 (±3 ngày)');

// In thống kê phân bố diện tích 5 cấp trong rừng Đà Lạt
var areaStats = ee.Image.pixelArea().divide(1e4) // ha
  .addBands(nesterov.select('risk_level'))
  .reduceRegion({
    reducer: ee.Reducer.sum().group({ groupField: 1, groupName: 'risk_level' }),
    geometry: roi,
    scale: cfg.SCALE_M,
    maxPixels: 1e9
  });
print('Diện tích rừng theo 5 cấp Nesterov (ha) ngày ' + TARGET_DATE + ':', areaStats);

exports.computeNesterovMap = computeNesterovMap;
