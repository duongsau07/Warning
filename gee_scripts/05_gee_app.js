// ============================================================================
// 05_gee_app.js - Giai đoạn 5: Ứng dụng Google Earth Engine App (GEE App)
// Chức năng:
//  - Bản đồ nguy cơ 5 cấp màu, chọn ngày dự báo (Hôm nay, +1, +2, +3 ngày)
//  - Lớp điểm cháy gần đây VIIRS NOAA-20 kèm giờ quan sát
//  - Bấm vào ô lưới để xem chi tiết: nhiệt độ, độ ẩm, ngày không mưa, NDMI, độ dốc
//  - Hiển thị tuổi dữ liệu mới nhất của từng nguồn
//  - Xử lý thiếu dữ liệu / mây dày rõ ràng (không báo "an toàn" giả)
// ============================================================================

var cfg = require('users/YOUR_USERNAME/dalat-wildfire:00_config.js').CONFIG;
var roiMod = require('users/YOUR_USERNAME/dalat-wildfire:01_roi_and_forest_mask.js');
var featMod = require('users/YOUR_USERNAME/dalat-wildfire:02_features_500m.js');
var nestMod = require('users/YOUR_USERNAME/dalat-wildfire:03_nesterov_baseline.js');

var roi = roiMod.getDalatROI();
var forestMask = roiMod.getForestMask(roi, false);

// --- Khởi tạo giao diện 2 khung (Bản đồ + Bảng điều khiển) ---
ui.root.clear();
var mapPanel = ui.Map();
mapPanel.setCenter(cfg.CENTER.lon, cfg.CENTER.lat, cfg.CENTER.zoom);
mapPanel.setOptions('HYBRID');
mapPanel.style().set('cursor', 'crosshair');

var sidePanel = ui.Panel({
  style: { width: '360px', padding: '12px', backgroundColor: '#FFFFFF' }
});
ui.root.add(ui.SplitPanel(sidePanel, mapPanel));

// Tiêu đề & Tuyên bố giới hạn
sidePanel.add(ui.Label({
  value: 'Cảnh báo sớm nguy cơ cháy rừng — Đà Lạt',
  style: { fontSize: '18px', fontWeight: 'bold', color: '#B71C1C', margin: '0 0 4px 0' }
}));
sidePanel.add(ui.Label({
  value: 'Công cụ hỗ trợ dự báo điều kiện dễ cháy (ô lưới 500 m), không khẳng định nơi chắc chắn cháy và không thay thế cảnh báo chính thức của Kiểm lâm.',
  style: { fontSize: '11px', color: '#555555', margin: '0 0 10px 0' }
}));

// Chọn ngày gốc & bước dự báo 0..3 ngày
var todayStr = ee.Date(Date.now()).format('YYYY-MM-dd').getInfo();
var dateBox = ui.Textbox({
  value: todayStr,
  placeholder: 'YYYY-MM-dd',
  style: { stretch: 'horizontal' }
});
var leadSelect = ui.Select({
  items: [
    { label: 'Hôm nay (D+0 - Quan trắc gần nhất)', value: 0 },
    { label: 'Dự báo +1 ngày (GFS 13h)', value: 1 },
    { label: 'Dự báo +2 ngày (GFS 13h)', value: 2 },
    { label: 'Dự báo +3 ngày (GFS 13h)', value: 3 }
  ],
  value: 1,
  style: { stretch: 'horizontal' }
});

var refreshBtn = ui.Button({
  label: 'Cập nhật bản đồ nguy cơ',
  style: { stretch: 'horizontal', color: '#B71C1C', fontWeight: 'bold' }
});

sidePanel.add(ui.Label('Ngày tham chiếu (YYYY-MM-dd):', { fontWeight: 'bold', fontSize: '12px' }));
sidePanel.add(dateBox);
sidePanel.add(ui.Label('Khung dự báo:', { fontWeight: 'bold', fontSize: '12px', margin: '6px 0 0 0' }));
sidePanel.add(leadSelect);
sidePanel.add(refreshBtn);

// Bảng tuổi dữ liệu
var freshnessPanel = ui.Panel({ style: { margin: '10px 0', padding: '8px', backgroundColor: '#F5F7FA' } });
sidePanel.add(freshnessPanel);

// Bảng giải thích chi tiết ô (Inspector)
var inspectorPanel = ui.Panel({ style: { margin: '8px 0', padding: '8px', backgroundColor: '#FFF8E1' } });
inspectorPanel.add(ui.Label('Bấm vào bất kỳ ô rừng nào trên bản đồ để xem giải thích chi tiết.', { fontSize: '12px' }));
sidePanel.add(inspectorPanel);

// Chú giải 5 cấp màu
var legendPanel = ui.Panel({ style: { margin: '10px 0' } });
legendPanel.add(ui.Label('Chú giải 5 cấp nguy cơ (Nesterov):', { fontWeight: 'bold', fontSize: '12px' }));
for (var i = 0; i < cfg.NESTEROV.LABELS.length; i++) {
  var row = ui.Panel({ layout: ui.Panel.Layout.Flow('horizontal'), style: { margin: '2px 0' } });
  row.add(ui.Label('', {
    backgroundColor: cfg.NESTEROV.PALETTE[i],
    padding: '7px',
    margin: '2px 8px 2px 0'
  }));
  row.add(ui.Label(cfg.NESTEROV.LABELS[i], { fontSize: '12px' }));
  legendPanel.add(row);
}
sidePanel.add(legendPanel);

// Biến lưu ảnh stack hiện tại để Inspector truy vấn
var currentStack = null;

function loadFreshnessInfo(refDateStr) {
  freshnessPanel.clear();
  freshnessPanel.add(ui.Label('Tuổi dữ liệu các nguồn (đang kiểm tra...)', { fontWeight: 'bold', fontSize: '12px' }));

  var sources = [
    { name: 'Sentinel-2 SR', id: cfg.DATASETS.S2_SR },
    { name: 'GFS 0.25° (Dự báo)', id: cfg.DATASETS.GFS },
    { name: 'ERA5-Land', id: cfg.DATASETS.ERA5_LAND_HOURLY },
    { name: 'CHIRPS Mưa', id: cfg.DATASETS.CHIRPS },
    { name: 'VIIRS NOAA-20', id: cfg.DATASETS.VIIRS_NOAA20 }
  ];

  sources.forEach(function(src) {
    var latest = ee.ImageCollection(src.id).filterBounds(roi).sort('system:time_start', false).first();
    latest.date().format('YYYY-MM-dd HH:mm').evaluate(function(dt, err) {
      var text = err || !dt
        ? src.name + ': Không khả dụng / Mất kết nối'
        : src.name + ': ' + dt + ' UTC';
      freshnessPanel.add(ui.Label('• ' + text, { fontSize: '11px', color: err ? '#C62828' : '#263238' }));
    });
  });
}

function updateMap() {
  var refDate = dateBox.getValue();
  var leadDays = leadSelect.getValue();
  mapPanel.layers().reset();

  var features = featMod.buildFeatureStack500m(roi, refDate, leadDays);
  var nesterov = nestMod.computeNesterovMap(roi, refDate, cfg.NESTEROV.RAIN_RESET_MM, 30);
  currentStack = features.addBands(nesterov).updateMask(forestMask);

  mapPanel.addLayer(
    currentStack.select('risk_level'),
    { min: 1, max: 5, palette: cfg.NESTEROV.PALETTE },
    'Nguy cơ cháy rừng (5 cấp) — D+' + leadDays,
    true, 0.8
  );

  // Lớp điểm nhiệt VIIRS NOAA-20 trong 48 giờ gần nhất
  var viirsCol = ee.ImageCollection(cfg.DATASETS.VIIRS_NOAA20)
    .filterBounds(roi)
    .filterDate(ee.Date(refDate).advance(-2, 'day'), ee.Date(refDate).advance(1, 'day'));
  var viirsFire = viirsCol.select('FireMask').max().gte(7).selfMask().clip(roi);
  mapPanel.addLayer(viirsFire, { palette: ['#FF1744'] }, 'Điểm cháy VIIRS NOAA-20 (48h gần nhất)', true);

  mapPanel.addLayer(roi, { color: '#FFFFFF' }, 'Ranh giới Đà Lạt', true, 0.35);
  loadFreshnessInfo(refDate);
}

// Xử lý click vào bản đồ -> Giải thích chi tiết ô
mapPanel.onClick(function(coords) {
  inspectorPanel.clear();
  inspectorPanel.add(ui.Label(
    'Đang đọc ô 500 m tại (' + coords.lat.toFixed(4) + ', ' + coords.lon.toFixed(4) + ')...',
    { fontSize: '12px', color: '#666' }
  ));

  if (!currentStack) return;
  var pt = ee.Geometry.Point([coords.lon, coords.lat]);
  currentStack.reduceRegion({
    reducer: ee.Reducer.first(),
    geometry: pt,
    scale: cfg.SCALE_M
  }).evaluate(function(val, err) {
    inspectorPanel.clear();
    if (err || !val || val.risk_level === null || val.risk_level === undefined) {
      inspectorPanel.add(ui.Label(
        '⚠ KHÔNG CÓ DỮ LIỆU / NGOÀI VÙNG RỪNG (hoặc mây che phủ hoàn toàn). Hệ thống không hiển thị mức "An toàn" giả.',
        { fontSize: '12px', fontWeight: 'bold', color: '#C62828' }
      ));
      return;
    }

    var lvl = val.risk_level;
    inspectorPanel.add(ui.Label('Kết quả giải thích ô 500 m', { fontWeight: 'bold', fontSize: '13px' }));
    inspectorPanel.add(ui.Label(
      'Cấp nguy cơ: ' + cfg.NESTEROV.LABELS[lvl - 1] + ' (P = ' + Math.round(val.nesterov_P) + ')',
      { fontWeight: 'bold', color: cfg.NESTEROV.PALETTE[lvl - 1], fontSize: '12px' }
    ));
    var lines = [
      'Nhiệt độ 13h (T): ' + (val.T_13h_C !== null ? val.T_13h_C.toFixed(1) + ' °C' : 'Thiếu'),
      'Điểm sương (Td) / Độ ẩm (RH): ' + (val.Td_13h_C !== null ? val.Td_13h_C.toFixed(1) + ' °C' : 'Thiếu') +
        ' / ' + (val.RH_13h_pct !== null ? val.RH_13h_pct.toFixed(0) + '%' : 'Thiếu'),
      'Số ngày liên tiếp không mưa: ' + (val.dry_days !== null ? Math.round(val.dry_days) + ' ngày' : 'Thiếu'),
      'Độ ẩm thực vật NDMI / NDVI: ' + (val.NDMI !== null ? val.NDMI.toFixed(2) : 'Mây che') +
        ' / ' + (val.NDVI !== null ? val.NDVI.toFixed(2) : 'Mây che'),
      'Tuổi ảnh Sentinel-2: ' + (val.s2_age_days !== null ? Math.round(val.s2_age_days) + ' ngày' : 'Thiếu ảnh sạch'),
      'Độ cao / Độ dốc: ' + (val.elevation !== null ? Math.round(val.elevation) + ' m' : '—') +
        ' / ' + (val.slope !== null ? val.slope.toFixed(1) + '°' : '—')
    ];
    lines.forEach(function(line) {
      inspectorPanel.add(ui.Label('• ' + line, { fontSize: '11px' }));
    });
  });
});

refreshBtn.onClick(updateMap);
updateMap();
