// ============================================================================
// 02_features_500m.js - Giai đoạn 2: Xử lý dữ liệu & Tạo đặc trưng lưới 500 m
// - Sentinel-2 + Cloud Score+: NDVI, NDMI = (B8 - B11)/(B8 + B11) (10-15 ngày trước ngày dự báo)
// - ERA5-Land (quá khứ) & GFS 0.25° (dự báo 1-3 ngày) lúc 13h ICT (06 UTC)
// - Hiệu chỉnh nhiệt độ theo độ cao SRTM cho địa hình dốc Đà Lạt
// - Số ngày liên tiếp không mưa, độ dốc, hướng sườn, khoảng cách tới nương rẫy/khu dân cư
// ============================================================================

var cfg = require('users/YOUR_USERNAME/dalat-wildfire:00_config.js').CONFIG;

/**
 * 1. Tổng hợp Sentinel-2 NDVI & NDMI trong [targetDate - days, targetDate).
 * CHỈ DÙNG ẢNH TRƯỚC NGÀY DỰ BÁO để tránh rò rỉ dữ liệu.
 * Trả về cả band 's2_age_days' để báo rõ tuổi ảnh (không báo an toàn giả khi mây dày).
 */
function getSentinel2Indices(roi, targetDateStr, lookbackDays) {
  var endDate = ee.Date(targetDateStr);
  var startDate = endDate.advance(-(lookbackDays || cfg.S2_COMPOSITE_DAYS), 'day');

  var s2 = ee.ImageCollection(cfg.DATASETS.S2_SR)
    .filterBounds(roi)
    .filterDate(startDate, endDate);

  var csPlus = ee.ImageCollection(cfg.DATASETS.CLOUD_SCORE_PLUS)
    .filterBounds(roi)
    .filterDate(startDate, endDate);

  var linked = s2.linkCollection(csPlus, [cfg.CLOUD_SCORE_BAND]);

  var processed = linked.map(function(img) {
    var clearMask = img.select(cfg.CLOUD_SCORE_BAND).gte(cfg.CLOUD_SCORE_THRESHOLD);
    var ndvi = img.normalizedDifference(['B8', 'B4']).rename('NDVI');
    var ndmi = img.normalizedDifference(['B8', 'B11']).rename('NDMI');
    var ageDays = ee.Image.constant(endDate.difference(img.date(), 'day'))
      .toFloat()
      .rename('s2_age_days');
    return img.addBands([ndvi, ndmi, ageDays])
      .select(['NDVI', 'NDMI', 's2_age_days'])
      .updateMask(clearMask);
  });

  // Dùng mosaic ảnh sạch gần nhất (qualityMosaic theo -ageDays) và median để ổn định
  var composite = processed.median().select(['NDVI', 'NDMI']);
  var minAge = processed.select('s2_age_days').min().rename('s2_age_days');

  return composite.addBands(minAge).clip(roi);
}

/**
 * 2. Các lớp địa hình & tiếp cận tĩnh từ SRTM + WorldCover.
 * Tính độ cao, độ dốc, hướng sườn, khoảng cách tới đất nông nghiệp/đô thị (proxy nương rẫy & đường).
 */
function getStaticLayers(roi) {
  var srtm = ee.Image(cfg.DATASETS.SRTM).select('elevation').clip(roi);
  var terrain = ee.Terrain.products(srtm);
  var slope = terrain.select('slope');
  var aspect = terrain.select('aspect');

  var wc = ee.ImageCollection(cfg.DATASETS.WORLDCOVER).first().select('Map').clip(roi);
  // Lớp 40: Cropland (nương rẫy/canh tác), Lớp 50: Built-up (khu dân cư/đường sá)
  var humanSource = wc.eq(40).or(wc.eq(50));
  var distToAgriUrbanM = humanSource
    .fastDistanceTransform(256).sqrt().multiply(10) // xấp xỉ mét trên lưới 10m WorldCover
    .clamp(0, 5000)
    .rename('dist_human_m');

  return srtm.addBands([slope, aspect, distToAgriUrbanM]);
}

/**
 * 3. Thời tiết quá khứ 13h ICT (06 UTC) từ ERA5-Land + lượng mưa ngày.
 * Có hiệu chỉnh nhiệt độ theo độ cao SRTM so với độ cao trung bình ô lưới ERA5.
 */
function getEra5Daily13h(roi, dateStr, srtmElevation) {
  var dayStart = ee.Date(dateStr);
  var dayEnd = dayStart.advance(1, 'day');

  // Lấy đúng khung 06:00 UTC (= 13:00 giờ Việt Nam)
  var at13h = ee.ImageCollection(cfg.DATASETS.ERA5_LAND_HOURLY)
    .filterBounds(roi)
    .filterDate(dayStart, dayEnd)
    .filter(ee.Filter.calendarRange(cfg.LOCAL_13H_UTC, cfg.LOCAL_13H_UTC, 'hour'))
    .first();

  var tempC = at13h.select('temperature_2m').subtract(273.15);
  var dewC = at13h.select('dewpoint_temperature_2m').subtract(273.15);
  var uWind = at13h.select('u_component_of_wind_10m');
  var vWind = at13h.select('v_component_of_wind_10m');
  var windMs = uWind.hypot(vWind).rename('wind_ms');

  // Hiệu chỉnh nhiệt độ theo độ cao địa hình Đà Lạt
  var coarseElev = srtmElevation.reduceResolution({
    reducer: ee.Reducer.mean(), maxPixels: 4096
  }).reproject({ crs: 'EPSG:4326', scale: 9000 });
  var deltaElev = srtmElevation.subtract(coarseElev);
  var tempAdjC = tempC.add(deltaElev.multiply(cfg.LAPSE_RATE_C_PER_M)).rename('T_13h_C');
  var dewAdjC = dewC.add(deltaElev.multiply(-0.002)).min(tempAdjC).rename('Td_13h_C');

  // Độ ẩm tương đối RH (%) theo công thức Magnus
  var rh = ee.Image().expression(
    '100 * exp((17.625 * Td) / (243.04 + Td)) / exp((17.625 * T) / (243.04 + T))',
    { T: tempAdjC, Td: dewAdjC }
  ).clamp(5, 100).rename('RH_13h_pct');

  // Tổng lượng mưa ngày từ CHIRPS (mm/ngày)
  var rainMm = ee.ImageCollection(cfg.DATASETS.CHIRPS)
    .filterBounds(roi)
    .filterDate(dayStart, dayEnd)
    .sum()
    .select([0], ['rain_mm'])
    .unmask(0);

  return ee.Image.cat([tempAdjC, dewAdjC, rh, windMs, rainMm]).clip(roi);
}

/**
 * 4. Thời tiết dự báo 1-3 ngày từ GFS 0.25° tại 13h ICT (06 UTC).
 */
function getGfsForecast13h(roi, forecastLeadDays, srtmElevation) {
  var latestRun = ee.ImageCollection(cfg.DATASETS.GFS)
    .filterBounds(roi)
    .sort('creation_time', false)
    .first();
  var creationTime = ee.Date(latestRun.get('creation_time'));

  // Tìm giờ dự báo khớp 06:00 UTC của ngày đích (D + forecastLeadDays)
  var targetDay = creationTime.advance(forecastLeadDays, 'day');
  var target13h = ee.Date.fromYMD(
    targetDay.get('year'), targetDay.get('month'), targetDay.get('day')
  ).advance(cfg.LOCAL_13H_UTC, 'hour');

  var leadHours = target13h.difference(creationTime, 'hour').round();

  var gfsImg = ee.ImageCollection(cfg.DATASETS.GFS)
    .filter(ee.Filter.eq('creation_time', creationTime.millis()))
    .filter(ee.Filter.gte('forecast_hours', leadHours.subtract(3)))
    .filter(ee.Filter.lte('forecast_hours', leadHours.add(3)))
    .sort('forecast_hours')
    .first();

  var tempC = gfsImg.select('temperature_2m_above_ground');
  var rhRaw = gfsImg.select('relative_humidity_2m_above_ground').clamp(5, 100);
  var windMs = gfsImg.select('u_component_of_wind_10m_above_ground')
    .hypot(gfsImg.select('v_component_of_wind_10m_above_ground'))
    .rename('wind_ms');

  // Hiệu chỉnh nhiệt độ theo độ cao SRTM so với độ cao trung bình ô GFS (~27.8 km)
  var gfsElev = srtmElevation.reduceResolution({
    reducer: ee.Reducer.mean(), maxPixels: 8192
  }).reproject({ crs: 'EPSG:4326', scale: 27800 });
  var tempAdjC = tempC.add(srtmElevation.subtract(gfsElev).multiply(cfg.LAPSE_RATE_C_PER_M))
    .rename('T_13h_C');

  // Tính điểm sương Td từ T và RH (công thức Magnus nghịch đảo)
  var tdAdjC = ee.Image().expression(
    '(243.04 * (log(RH / 100.0) + (17.625 * T) / (243.04 + T))) / ' +
    '(17.625 - (log(RH / 100.0) + (17.625 * T) / (243.04 + T)))',
    { T: tempAdjC, RH: rhRaw }
  ).min(tempAdjC).rename('Td_13h_C');

  // Ước lượng mưa 24h dự báo từ tổng tốc độ mưa (kg/m2/s * 3600 * step)
  var rainWindow = ee.ImageCollection(cfg.DATASETS.GFS)
    .filter(ee.Filter.eq('creation_time', creationTime.millis()))
    .filter(ee.Filter.gt('forecast_hours', leadHours.subtract(24)))
    .filter(ee.Filter.lte('forecast_hours', leadHours))
    .select('precipitation_rate_surface');
  // Mỗi mốc GFS cách nhau ~3h trong 3 ngày đầu => nhân 3600 * 3 để đổi sang mm
  var rain24hMm = rainWindow.sum().multiply(10800).rename('rain_mm');

  return ee.Image.cat([
    tempAdjC, tdAdjC, rhRaw.rename('RH_13h_pct'), windMs, rain24hMm
  ]).clip(roi).set({
    gfs_creation_time: creationTime.format('YYYY-MM-dd HH:mm'),
    forecast_target_utc: target13h.format('YYYY-MM-dd HH:mm')
  });
}

/**
 * 5. Tính số ngày liên tiếp không mưa (dry_days) trước targetDate từ CHIRPS.
 */
function getConsecutiveDryDays(roi, targetDateStr, rainThresholdMm, maxDays) {
  var endDate = ee.Date(targetDateStr);
  var lookback = maxDays || cfg.NESTEROV.LOOKBACK_DAYS;
  var threshold = rainThresholdMm || cfg.NESTEROV.RAIN_RESET_MM;
  var startDate = endDate.advance(-lookback, 'day');

  var chirps = ee.ImageCollection(cfg.DATASETS.CHIRPS)
    .filterBounds(roi)
    .filterDate(startDate, endDate)
    .sort('system:time_start', true);

  var init = ee.Image.constant(0).toFloat().rename('dry_days').clip(roi);
  var dryDays = chirps.iterate(function(rainImg, acc) {
    acc = ee.Image(acc);
    var isRainy = rainImg.select(0).gte(threshold);
    return acc.add(1).where(isRainy, 0);
  }, init);

  return ee.Image(dryDays).rename('dry_days').clip(roi);
}

/**
 * Đưa toàn bộ lớp đặc trưng về lưới chuẩn 500 m.
 */
function buildFeatureStack500m(roi, targetDateStr, useGfsLeadDays) {
  var staticLayers = getStaticLayers(roi);
  var s2 = getSentinel2Indices(roi, targetDateStr, cfg.S2_COMPOSITE_DAYS);
  var weather = (useGfsLeadDays && useGfsLeadDays > 0)
    ? getGfsForecast13h(roi, useGfsLeadDays, staticLayers.select('elevation'))
    : getEra5Daily13h(roi, targetDateStr, staticLayers.select('elevation'));
  var dryDays = getConsecutiveDryDays(roi, targetDateStr, cfg.NESTEROV.RAIN_RESET_MM, 45);

  return ee.Image.cat([s2, weather, dryDays, staticLayers])
    .reproject({ crs: 'EPSG:4326', scale: cfg.SCALE_M })
    .clip(roi);
}

exports.getSentinel2Indices = getSentinel2Indices;
exports.getStaticLayers = getStaticLayers;
exports.getEra5Daily13h = getEra5Daily13h;
exports.getGfsForecast13h = getGfsForecast13h;
exports.getConsecutiveDryDays = getConsecutiveDryDays;
exports.buildFeatureStack500m = buildFeatureStack500m;
