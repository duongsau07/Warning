// ============================================================================
// 04_random_forest_ml.js - Giai đoạn 4: Mô hình Học máy Random Forest (Xác suất)
// - Gom điểm cháy FIRMS trong rừng, loại trùng lặp & nguồn nhiệt không phải cháy rừng
// - Lấy mẫu không cháy cùng mùa (tỷ lệ 1:3)
// - Chia dữ liệu THEO THỜI GIAN: huấn luyện năm cũ, kiểm tra năm mới (không chia ngẫu nhiên!)
// - Huấn luyện smileRandomForest ở chế độ PROBABILITY & xem độ quan trọng đặc trưng
// ============================================================================

var cfg = require('users/YOUR_USERNAME/dalat-wildfire:00_config.js').CONFIG;
var roiMod = require('users/YOUR_USERNAME/dalat-wildfire:01_roi_and_forest_mask.js');
var featMod = require('users/YOUR_USERNAME/dalat-wildfire:02_features_500m.js');
var nestMod = require('users/YOUR_USERNAME/dalat-wildfire:03_nesterov_baseline.js');

// Thay bằng Asset bảng lịch sử điểm cháy FIRMS bạn đã upload lên Earth Engine (từ firms_loader.py)
// Yêu cầu cột: 'acq_date' (YYYY-MM-dd), 'year' (int), 'label' (1 = cháy rừng, 0 = không cháy)
var FIRMS_SAMPLES_ASSET = 'projects/YOUR_PROJECT/assets/dalat_firms_samples_2019_2025';

var FEATURE_BANDS = [
  'NDVI', 'NDMI', 'T_13h_C', 'Td_13h_C', 'RH_13h_pct',
  'wind_ms', 'rain_mm', 'dry_days', 'nesterov_P',
  'elevation', 'slope', 'aspect', 'dist_human_m'
];

/**
 * Tạo tập mẫu âm (không cháy, tỷ lệ 1:3) cùng mùa khô trong vùng rừng, cách điểm cháy >= 1.5 km.
 */
function generateNegativeSamples(roi, forestMask, positiveFc, ratio) {
  var bufferZone = positiveFc.geometry().buffer(1500);
  var safeForest = forestMask.clip(roi).updateMask(
    ee.Image.constant(1).clip(bufferZone).unmask(0).not()
  );
  var nNeg = positiveFc.size().multiply(ratio || 3);
  return safeForest.stratifiedSample({
    numPoints: nNeg,
    classBand: 'forest_mask',
    region: roi,
    scale: cfg.SCALE_M,
    seed: 42,
    geometries: true
  }).map(function(f) {
    return f.set('label', 0);
  });
}

/**
 * Huấn luyện Random Forest chế độ PROBABILITY theo phân tách năm (Temporal Split).
 * trainMaxYear: VD 2023 -> Train <= 2023, Test >= 2024.
 */
function trainAndEvaluateTemporal(samplesWithFeatures, trainMaxYear) {
  var trainSet = samplesWithFeatures.filter(ee.Filter.lte('year', trainMaxYear));
  var testSet = samplesWithFeatures.filter(ee.Filter.gt('year', trainMaxYear));

  var rfProb = ee.Classifier.smileRandomForest({
    numberOfTrees: 200,
    variablesPerSplit: 4,
    minLeafPopulation: 5,
    bagFraction: 0.7,
    seed: 42
  }).setOutputMode('PROBABILITY');

  var trained = rfProb.train({
    features: trainSet,
    classProperty: 'label',
    inputProperties: FEATURE_BANDS
  });

  // Kiểm tra trên tập năm mới
  var scored = testSet.classify(trained, 'fire_prob');
  var threshold = 0.45;
  var predicted = scored.map(function(f) {
    return f.set('pred', ee.Number(f.get('fire_prob')).gte(threshold).toInt());
  });

  var cm = predicted.errorMatrix('label', 'pred');
  print('Ma trận nhầm lẫn trên tập năm mới (> ' + trainMaxYear + '):', cm);
  print('Độ chính xác tổng thể (OA):', cm.accuracy());
  print('Recall (Producer accuracy lớp cháy):', cm.producersAccuracy());
  print('Precision (Consumer accuracy lớp cháy):', cm.consumersAccuracy());
  print('Độ quan trọng đặc trưng (Feature Importance):', trained.explain().get('importance'));

  return trained;
}

/**
 * Áp dụng mô hình RF đã huấn luyện để vẽ bản đồ xác suất cháy 500 m cho một ngày cụ thể.
 */
function predictProbabilityMap(roi, forestMask, trainedClassifier, targetDateStr, gfsLeadDays) {
  var features = featMod.buildFeatureStack500m(roi, targetDateStr, gfsLeadDays);
  var nesterov = nestMod.computeNesterovMap(roi, targetDateStr, cfg.NESTEROV.RAIN_RESET_MM, 30);
  var stack = features.addBands(nesterov.select('nesterov_P')).updateMask(forestMask);

  var prob = stack.select(FEATURE_BANDS).classify(trainedClassifier).rename('fire_prob');
  return prob;
}

print('Sẵn sàng huấn luyện Random Forest (Temporal Split). Hãy cập nhật FIRMS_SAMPLES_ASSET trước khi chạy.');

exports.FEATURE_BANDS = FEATURE_BANDS;
exports.generateNegativeSamples = generateNegativeSamples;
exports.trainAndEvaluateTemporal = trainAndEvaluateTemporal;
exports.predictProbabilityMap = predictProbabilityMap;
