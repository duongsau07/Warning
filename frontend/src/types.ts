export type ModelMode = 'combined' | 'nesterov' | 'rf';
export type NesterovProfile = 'standard' | 'vietnam';
export type ScenarioMode = 'normal' | 'heavy_cloud' | 'missing_weather' | 'gee_disconnected';
export type MapDisplayMode = 'grid' | 'ward';

export interface CellDriver {
  factor: string;
  value: string;
  severity: 'high' | 'medium' | 'low' | 'unknown';
  note: string;
}

export interface CellMetrics {
  temp_13h_c: number | null;
  dewpoint_13h_c: number | null;
  rh_13h_pct: number | null;
  wind_ms: number | null;
  rain_24h_mm: number | null;
  dry_days: number | null;
  ndvi: number | null;
  ndmi: number | null;
  s2_age_days: number | null;
  elevation_m: number | null;
  slope_deg: number | null;
  aspect_deg: number | null;
  dist_human_m: number | null;
}

export interface GridCell {
  cell_id: string;
  lat: number;
  lon: number;
  bounds: [[number, number], [number, number]];
  ward_id: string;
  ward_name: string;
  sub_compartment: string;
  risk_level: number | null;
  risk_roman: string;
  risk_label: string;
  risk_color: string;
  nesterov_p: number | null;
  nesterov_level: number | null;
  rf_probability: number | null;
  data_status: string;
  status_reason: string | null;
  metrics: CellMetrics;
  drivers: CellDriver[];
}

export interface WardSummary {
  ward_id: string;
  ward_name: string;
  sub_compartment: string;
  lat: number;
  lon: number;
  total_cells: number;
  alert_cells_iv_v: number;
  no_data_cells: number;
  risk_level: number | null;
  max_risk_level: number | null;
  risk_roman: string;
  risk_label: string;
  risk_color: string;
  advice: string;
  mean_nesterov_p: number | null;
  max_nesterov_p: number | null;
  mean_rf_probability: number | null;
  mean_temp_13h_c: number | null;
  mean_rh_13h_pct: number | null;
  mean_ndmi: number | null;
  mean_dry_days: number | null;
}

export interface ViirsHotspot {
  hotspot_id: string;
  satellite: string;
  lat: number;
  lon: number;
  ward_name: string;
  sub_compartment: string;
  observed_ict: string;
  observed_utc: string;
  confidence: string;
  frp_mw: number;
  in_forest: boolean;
  note: string;
}

export interface FreshnessSource {
  key: string;
  name: string;
  ee_id: string;
  purpose: string;
  latest_utc: string | null;
  age_hours: number | null;
  status: 'FRESH' | 'DELAYED_NORMAL' | 'STALE' | 'MISSING' | 'ERROR' | 'STATIC';
  note: string;
}

export interface FreshnessPayload {
  checked_at_ict: string;
  connection_status: string;
  warning: string | null;
  terra_notice?: string;
  sources: FreshnessSource[];
}

export type GeeOverlayKey = 'none' | 'sentinel2_rgb' | 'ndmi' | 'nesterov_raster';

export interface GeeTileLayerMeta {
  label: string;
  url: string;
  opacity: number;
}

export interface GeeTilesPayload {
  available: boolean;
  reason: string | null;
  layers: {
    sentinel2_rgb: GeeTileLayerMeta | null;
    ndmi: GeeTileLayerMeta | null;
    nesterov_raster: GeeTileLayerMeta | null;
  };
}

export interface CacheInfo {
  hit: boolean;
  cached_at_utc: string;
  cached_at_ict: string;
  age_minutes: number;
  ttl_minutes: number;
}

export interface ForecastPayload {
  status: string;
  source_mode: string;
  reference_date: string;
  forecast_date: string;
  lead_days: number;
  model_mode: ModelMode;
  nesterov_profile: NesterovProfile;
  error_message: string | null;
  disclaimer: string;
  center: { lat: number; lon: number };
  grid_size_m: number;
  summary: {
    total_forest_cells: number;
    no_data_cells: number;
    alert_cells_iv_v: number;
    level_counts: Record<string, number>;
    max_level: number | null;
    max_nesterov_p: number | null;
  };
  cells: GridCell[];
  wards: WardSummary[];
  viirs_hotspots: ViirsHotspot[];
  gee_tiles?: GeeTilesPayload;
  cache_info?: CacheInfo;
  freshness: FreshnessPayload;
}

export interface EvaluationPayload {
  training_data_source?: string;
  split_strategy: string;
  train_years: number[];
  test_years: number[];
  sample_ratio_fire_to_nonfire: string;
  train_size: number;
  test_size: number;
  rf_metrics: {
    recall: number;
    precision: number;
    false_alarm_rate: number;
    auc: number;
    confusion_matrix: { tp: number; fp: number; tn: number; fn: number };
  };
  nesterov_metrics: {
    recall: number;
    precision: number;
    false_alarm_rate: number;
    auc: number;
    confusion_matrix: { tp: number; fp: number; tn: number; fn: number };
  };
  regional_validation: Array<{
    zone: string;
    samples: number;
    rf_recall: number;
    rf_auc: number;
    nesterov_recall: number;
    nesterov_auc: number;
  }>;
  feature_importance: Array<{
    feature: string;
    label: string;
    importance: number;
  }>;
  recommendation: string;
  era5_optimism_note: string;
}

export interface AlertPreviewPayload {
  forecast_date: string;
  lead_days: number;
  triggered: boolean;
  alert_regions: WardSummary[];
  subject: string;
  message_text: string;
}

export interface AlertHistoryItem {
  timestamp_ict: string;
  forecast_date: string;
  lead_days: number;
  triggered: boolean;
  alert_region_count: number;
  dry_run: boolean;
  subject: string;
  delivery_results: Array<{
    channel: string;
    sent: boolean;
    dry_run: boolean;
    detail: string;
  }>;
}
