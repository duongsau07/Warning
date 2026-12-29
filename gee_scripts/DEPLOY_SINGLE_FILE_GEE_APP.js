// ============================================================================
// DEPLOY_SINGLE_FILE_GEE_APP.js
// BẢN ĐỘC LẬP 1 FILE — Dán thẳng vào https://code.earthengine.google.com/
// Bấm Run -> Apps -> New App để xuất bản GEE App chạy 100% ảnh vệ tinh thật!
// Đã kiểm chứng tên band thật trên dự án warning-519209 (không dùng MODIS Terra).
// ============================================================================

var BBOX = [108.32, 11.80, 108.61, 12.03];
var CENTER = { lon: 108.4583, lat: 11.9404, zoom: 11 };
var SCALE_M = 500;
var PALETTE = ['#2E7D32', '#8BC34A', '#FBC02D', '#F57C00', '#C62828'];
var LABELS = [
  'Cấp I - Thấp (≤ 300)',
  'Cấp II - Trung bình (301–1.000)',
  'Cấp III - Cao (1.001–4.000)',
  'Cấp IV - Nguy hiểm (4.001–10.000)',
  'Cấp V - Cực kỳ nguy hiểm (> 10.000)'
];

var roi = ee.Geometry.Rectangle(BBOX);
var srtm = ee.Image('USGS/SRTMGL1_003').select('elevation').clip(roi);
var terrain = ee.Terrain.products(srtm);
var wc = ee.ImageCollection('ESA/WorldCover/v200').first().select('Map').clip(roi);
var forestMask = wc.eq(10).selfMask();
var distHuman = wc.eq(40).or(wc.eq(50)).fastDistanceTransform(256).sqrt().multiply(10).clamp(0, 5000).rename('dist_human_m');
var deltaElev = srtm.subtract(1450.0);

function buildStack(refDateStr, leadDays, rainResetMm, thresholds) {
  var baseDate = ee.Date(refDateStr);
  var s2Start = baseDate.advance(-15, 'day');

  // 1. Sentinel-2 SR + Cloud Score+ (chỉ dùng ảnh trước ngày dự báo)
  var s2 = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED').filterBounds(roi).filterDate(s2Start, baseDate);
  var cs = ee.ImageCollection('GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED').filterBounds(roi).filterDate(s2Start, baseDate);
  var s2Masked = s2.linkCollection(cs, ['cs_cdf']).map(function(img) {
    var clear = img.select('cs_cdf').gte(0.60);
    var ndvi = img.normalizedDifference(['B8', 'B4']).rename('NDVI');
    var ndmi = img.normalizedDifference(['B8', 'B11']).rename('NDMI');
    var age = ee.Image.constant(baseDate.difference(img.date(), 'day')).toFloat().rename('s2_age_days');
    return img.addBands([ndvi, ndmi, age]).select(['B4', 'B3', 'B2', 'NDVI', 'NDMI', 's2_age_days']).updateMask(clear);
  });
  var s2Med = s2Masked.select(['B4', 'B3', 'B2', 'NDVI', 'NDMI']).median();
  var s2Age = s2Masked.select('s2_age_days').min().rename('s2_age_days');

  // 2. Nesterov 24 ngày hoàn chỉnh từ ERA5-Land (06 UTC = 13h ICT) + CHIRPS
  var era5Latest = ee.ImageCollection('ECMWF/ERA5_LAND/HOURLY')
    .filterDate(baseDate.advance(-45, 'day'), baseDate.advance(2, 'day'))
    .filterBounds(roi)
    .limit(1, 'system:time_start', false)
    .first();
  var era5EndRaw = ee.Date(era5Latest.get('system:time_start'));
  var era5EndDay = ee.Date.fromYMD(era5EndRaw.get('year'), era5EndRaw.get('month'), era5EndRaw.get('day'));
  var era5Start = era5EndDay.advance(-24, 'day');

  var initState = ee.Image.cat([
    ee.Image.constant(0).toFloat().rename('nesterov_P'),
    ee.Image.constant(0).toFloat().rename('dry_days')
  ]).clip(roi);

  var histState = ee.Image(ee.List.sequence(0, 23).iterate(function(offset, accImg) {
    var acc = ee.Image(accImg);
    var d0 = era5Start.advance(ee.Number(offset), 'day');
    var d1 = d0.advance(1, 'day');
    var dayCol = ee.ImageCollection('ECMWF/ERA5_LAND/HOURLY').filterBounds(roi).filterDate(d0, d1);
    var at06 = dayCol.filter(ee.Filter.calendarRange(6, 6, 'hour'));

    var updated = ee.Algorithms.If(at06.size().gt(0), (function() {
      var hr = ee.Image(at06.first());
      var t = hr.select('temperature_2m').subtract(273.15).add(deltaElev.multiply(-0.0065));
      var td = hr.select('dewpoint_temperature_2m').subtract(273.15).add(deltaElev.multiply(-0.002)).min(t);
      var chirps = ee.ImageCollection('UCSB-CHG/CHIRPS/DAILY').filterBounds(roi).filterDate(d0, d1);
      var eraRain = dayCol.select('total_precipitation_hourly').sum().multiply(1000.0).unmask(0).rename('rain_mm');
      var rain = ee.Image(ee.Algorithms.If(chirps.size().gt(0), chirps.sum().select([0], ['rain_mm']).unmask(0), eraRain));
      var term = t.max(0).multiply(t.subtract(td).max(0));
      var isRain = rain.gte(rainResetMm);
      return ee.Image.cat([
        acc.select('nesterov_P').add(term).where(isRain, 0).rename('nesterov_P'),
        acc.select('dry_days').add(1).where(isRain, 0).rename('dry_days')
      ]);
    })(), acc);
    return ee.Image(updated);
  }, initState));

  // 3. Nối tiếp dự báo GFS 0.25° lúc 13h ICT (06 UTC) cho D+0..D+leadDays
  var gfsStart = baseDate.advance(-3, 'day');
  var latestGfs = ee.ImageCollection('NOAA/GFS0P25')
    .filterDate(gfsStart, baseDate.advance(2, 'day'))
    .limit(1, 'creation_time', false)
    .first();
  var creationMs = latestGfs.get('creation_time');
  var creationDt = ee.Date(creationMs);
  var gfsRun = ee.ImageCollection('NOAA/GFS0P25')
    .filterDate(gfsStart, baseDate.advance(5, 'day'))
    .filter(ee.Filter.eq('creation_time', creationMs));

  var state = histState;
  var weather = null;
  for (var d = 0; d <= leadDays; d++) {
    var step13h = baseDate.advance(d, 'day').advance(6, 'hour');
    var leadH = step13h.difference(creationDt, 'hour').round().max(0);
    var cand = gfsRun
      .filter(ee.Filter.gte('forecast_hours', leadH.subtract(6)))
      .filter(ee.Filter.lte('forecast_hours', leadH.add(6)))
      .sort('forecast_hours');
    var stepImg = ee.Image(ee.Algorithms.If(cand.size().gt(0), cand.first(), gfsRun.sort('forecast_hours').first()));

    var tAdj = stepImg.select('temperature_2m_above_ground').add(deltaElev.multiply(-0.0065)).rename('T_13h_C');
    var rh = stepImg.select('relative_humidity_2m_above_ground').clamp(5, 100).rename('RH_13h_pct');
    var tdAdj = stepImg.select('dew_point_temperature_2m_above_ground').add(deltaElev.multiply(-0.002)).min(tAdj).rename('Td_13h_C');
    var wind = stepImg.select('u_component_of_wind_10m_above_ground').hypot(
      stepImg.select('v_component_of_wind_10m_above_ground')
    ).rename('wind_ms');
    var rainWin = gfsRun
      .filter(ee.Filter.gt('forecast_hours', leadH.subtract(24)))
      .filter(ee.Filter.lte('forecast_hours', leadH))
      .filter(ee.Filter.listContains('system:band_names', 'precipitation_rate'))
      .select('precipitation_rate');
    var rain24 = ee.Image(ee.Algorithms.If(
      rainWin.size().gt(0),
      rainWin.mean().multiply(86400.0).unmask(0).rename('rain_mm'),
      ee.Image.constant(0).toFloat().rename('rain_mm')
    ));
    var dailyTerm = tAdj.max(0).multiply(tAdj.subtract(tdAdj).max(0));
    var isRainy = rain24.gte(rainResetMm);
    state = ee.Image.cat([
      state.select('nesterov_P').add(dailyTerm).where(isRainy, 0).rename('nesterov_P'),
      state.select('dry_days').add(1).where(isRainy, 0).rename('dry_days')
    ]);
    weather = ee.Image.cat([tAdj, tdAdj, rh, wind, rain24]);
  }

  var pImg = state.select('nesterov_P');
  var risk = ee.Image.constant(1).toByte()
    .where(pImg.gt(thresholds[0]).and(pImg.lte(thresholds[1])), 2)
    .where(pImg.gt(thresholds[1]).and(pImg.lte(thresholds[2])), 3)
    .where(pImg.gt(thresholds[2]).and(pImg.lte(thresholds[3])), 4)
    .where(pImg.gt(thresholds[3]), 5)
    .updateMask(pImg.mask())
    .rename('risk_level');

  var full = ee.Image.cat([s2Med, s2Age, weather, state, risk, srtm, terrain.select(['slope', 'aspect']), distHuman])
    .updateMask(forestMask)
    .reproject({ crs: 'EPSG:4326', scale: SCALE_M })
    .clip(roi);

  return { stack: full, s2Rgb: s2Med.select(['B4', 'B3', 'B2']).clip(roi) };
}

// --- GIAO DIỆN GEE APP ---
ui.root.clear();
var mapPanel = ui.Map();
mapPanel.setCenter(CENTER.lon, CENTER.lat, CENTER.zoom);
mapPanel.setOptions('HYBRID');
mapPanel.style().set('cursor', 'crosshair');

var sidePanel = ui.Panel({ style: { width: '360px', padding: '12px', backgroundColor: '#FFFFFF' } });
ui.root.add(ui.SplitPanel(sidePanel, mapPanel));

sidePanel.add(ui.Label('Cảnh báo sớm cháy rừng — Đà Lạt (GEE App)', {
  fontSize: '17px', fontWeight: 'bold', color: '#B71C1C', margin: '0 0 4px 0'
}));
sidePanel.add(ui.Label(
  'Dự báo điều kiện dễ cháy trên ô lưới 500 m (1–3 ngày). Không khẳng định nơi chắc chắn cháy và không thay thế cảnh báo chính thức của Kiểm lâm.',
  { fontSize: '11px', color: '#555555', margin: '0 0 10px 0' }
));

var todayStr = ee.Date(Date.now()).format('YYYY-MM-dd').getInfo();
var dateBox = ui.Textbox({ value: todayStr, placeholder: 'YYYY-MM-dd', style: { stretch: 'horizontal' } });
var leadSelect = ui.Select({
  items: [
    { label: 'Hôm nay (D+0)', value: 0 },
    { label: 'Dự báo +1 ngày (D+1)', value: 1 },
    { label: 'Dự báo +2 ngày (D+2)', value: 2 },
    { label: 'Dự báo +3 ngày (D+3)', value: 3 }
  ],
  value: 1,
  style: { stretch: 'horizontal' }
});
var profileSelect = ui.Select({
  items: [
    { label: 'Ngưỡng Nesterov gốc (mưa ≥ 3mm)', value: 'standard' },
    { label: 'Hiệu chỉnh rừng thông Đà Lạt (mưa ≥ 5mm)', value: 'vietnam' }
  ],
  value: 'standard',
  style: { stretch: 'horizontal' }
});
var runBtn = ui.Button({ label: 'Cập nhật bản đồ nguy cơ', style: { stretch: 'horizontal', fontWeight: 'bold', color: '#B71C1C' } });

sidePanel.add(ui.Label('Ngày tham chiếu (YYYY-MM-dd):', { fontWeight: 'bold', fontSize: '12px' }));
sidePanel.add(dateBox);
sidePanel.add(ui.Label('Khung dự báo:', { fontWeight: 'bold', fontSize: '12px', margin: '6px 0 0 0' }));
sidePanel.add(leadSelect);
sidePanel.add(ui.Label('Bộ ngưỡng cảnh báo:', { fontWeight: 'bold', fontSize: '12px', margin: '6px 0 0 0' }));
sidePanel.add(profileSelect);
sidePanel.add(runBtn);

var inspectorPanel = ui.Panel({ style: { margin: '10px 0', padding: '8px', backgroundColor: '#FFF8E1' } });
inspectorPanel.add(ui.Label('Bấm vào bất kỳ ô rừng nào trên bản đồ để xem giải thích chi tiết.', { fontSize: '12px' }));
sidePanel.add(inspectorPanel);

var freshnessPanel = ui.Panel({ style: { margin: '8px 0', padding: '8px', backgroundColor: '#F5F7FA' } });
sidePanel.add(freshnessPanel);

var legendPanel = ui.Panel({ style: { margin: '8px 0' } });
legendPanel.add(ui.Label('Chú giải 5 cấp nguy cơ:', { fontWeight: 'bold', fontSize: '12px' }));
for (var i = 0; i < LABELS.length; i++) {
  var r = ui.Panel({ layout: ui.Panel.Layout.Flow('horizontal'), style: { margin: '2px 0' } });
  r.add(ui.Label('', { backgroundColor: PALETTE[i], padding: '7px', margin: '2px 8px 2px 0' }));
  r.add(ui.Label(LABELS[i], { fontSize: '11.5px' }));
  legendPanel.add(r);
}
sidePanel.add(legendPanel);

var activeStack = null;

function refreshFreshness(refStr) {
  freshnessPanel.clear();
  freshnessPanel.add(ui.Label('Tuổi dữ liệu các nguồn vệ tinh:', { fontWeight: 'bold', fontSize: '12px' }));
  var base = ee.Date(refStr);
  var srcs = [
    { name: 'Sentinel-2 SR', id: 'COPERNICUS/S2_SR_HARMONIZED', days: 30 },
    { name: 'GFS 0.25°', id: 'NOAA/GFS0P25', days: 5 },
    { name: 'ERA5-Land', id: 'ECMWF/ERA5_LAND/HOURLY', days: 30 },
    { name: 'CHIRPS', id: 'UCSB-CHG/CHIRPS/DAILY', days: 75 },
    { name: 'VIIRS NOAA-20', id: 'NASA/LANCE/NOAA20_VIIRS/C2', days: 10 }
  ];
  srcs.forEach(function(s) {
    ee.ImageCollection(s.id)
      .filterDate(base.advance(-s.days, 'day'), base.advance(2, 'day'))
      .filterBounds(roi)
      .limit(1, 'system:time_start', false)
      .first().date().format('YYYY-MM-dd HH:mm')
      .evaluate(function(dt, err) {
        freshnessPanel.add(ui.Label(
          '• ' + s.name + ': ' + (err || !dt ? 'Không khả dụng' : dt + ' UTC'),
          { fontSize: '11px', color: err ? '#C62828' : '#263238' }
        ));
      });
  });
}

function updateApp() {
  var refStr = dateBox.getValue();
  var lead = leadSelect.getValue();
  var isVn = profileSelect.getValue() === 'vietnam';
  var rainReset = isVn ? 5.0 : 3.0;
  var thresholds = isVn ? [400, 1200, 3500, 8500] : [300, 1000, 4000, 10000];

  mapPanel.layers().reset();
  var built = buildStack(refStr, lead, rainReset, thresholds);
  activeStack = built.stack;

  mapPanel.addLayer(built.s2Rgb, { min: 200, max: 2800, gamma: 1.2 }, 'Sentinel-2 RGB sạch mây (15 ngày)', false);
  mapPanel.addLayer(
    activeStack.select('NDMI'),
    { min: -0.2, max: 0.45, palette: ['#8D2D1E', '#E67E22', '#F4D03F', '#52BE80', '#145A32'] },
    'Độ ẩm tán lá NDMI (Sentinel-2)',
    false
  );
  mapPanel.addLayer(
    activeStack.select('risk_level'),
    { min: 1, max: 5, palette: PALETTE },
    'Nguy cơ cháy rừng 5 cấp — D+' + lead,
    true, 0.8
  );

  // Điểm cháy VIIRS NOAA-20 (72h gần nhất)
  var viirs = ee.ImageCollection('NASA/LANCE/NOAA20_VIIRS/C2')
    .filterDate(ee.Date(refStr).advance(-3, 'day'), ee.Date(refStr).advance(1, 'day'))
    .filterBounds(roi)
    .select('confidence').max().gt(0).selfMask().clip(roi);
  mapPanel.addLayer(viirs, { palette: ['#FF1744'] }, 'Điểm cháy VIIRS NOAA-20 (72h)', true);
  mapPanel.addLayer(roi, { color: '#FFFFFF' }, 'Ranh giới Đà Lạt', true, 0.25);

  refreshFreshness(refStr);
}

mapPanel.onClick(function(coords) {
  inspectorPanel.clear();
  inspectorPanel.add(ui.Label('Đang đọc ô 500 m tại (' + coords.lat.toFixed(4) + ', ' + coords.lon.toFixed(4) + ')...', { fontSize: '11.5px' }));
  if (!activeStack) return;
  activeStack.reduceRegion({
    reducer: ee.Reducer.first(),
    geometry: ee.Geometry.Point([coords.lon, coords.lat]),
    scale: SCALE_M
  }).evaluate(function(v, err) {
    inspectorPanel.clear();
    if (err || !v || v.risk_level === null || v.risk_level === undefined) {
      inspectorPanel.add(ui.Label(
        '⚠ KHÔNG CÓ DỮ LIỆU / NGOÀI VÙNG RỪNG. Hệ thống không hiển thị mức "An toàn" giả.',
        { fontSize: '11.5px', fontWeight: 'bold', color: '#C62828' }
      ));
      return;
    }
    inspectorPanel.add(ui.Label('Giải thích ô rừng 500 m:', { fontWeight: 'bold', fontSize: '12.5px' }));
    inspectorPanel.add(ui.Label(LABELS[v.risk_level - 1] + ' (P = ' + Math.round(v.nesterov_P) + ')', {
      fontWeight: 'bold', color: PALETTE[v.risk_level - 1], fontSize: '12px'
    }));
    [
      'Nhiệt độ / Điểm sương 13h: ' + v.T_13h_C.toFixed(1) + '°C / ' + v.Td_13h_C.toFixed(1) + '°C (RH ' + v.RH_13h_pct.toFixed(0) + '%)',
      'Số ngày liên tiếp không mưa: ' + Math.round(v.dry_days) + ' ngày',
      'NDMI / NDVI: ' + (v.NDMI !== null ? v.NDMI.toFixed(2) : 'Mây che') + ' / ' + (v.NDVI !== null ? v.NDVI.toFixed(2) : 'Mây che'),
      'Tuổi ảnh Sentinel-2: ' + (v.s2_age_days !== null ? Math.round(v.s2_age_days) + ' ngày' : 'Thiếu ảnh sạch'),
      'Độ cao / Độ dốc: ' + Math.round(v.elevation) + ' m / ' + v.slope.toFixed(1) + '°',
      'Cách nương rẫy/đường: ' + Math.round(v.dist_human_m) + ' m'
    ].forEach(function(line) {
      inspectorPanel.add(ui.Label('• ' + line, { fontSize: '11px' }));
    });
  });
});

runBtn.onClick(updateApp);
updateApp();
