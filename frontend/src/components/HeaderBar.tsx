import React from 'react';
import { BarChart3, Bell, Download, Flame, RefreshCw, Settings } from 'lucide-react';
import type { CacheInfo, MapDisplayMode, ModelMode, NesterovProfile, ScenarioMode } from '../types';

interface HeaderBarProps {
  sourceMode: string;
  forecastDate: string;
  cacheInfo?: CacheInfo;
  refreshing: boolean;
  canInstallPwa: boolean;
  leadDays: number;
  onLeadDaysChange: (d: number) => void;
  modelMode: ModelMode;
  onModelModeChange: (m: ModelMode) => void;
  profile: NesterovProfile;
  onProfileChange: (p: NesterovProfile) => void;
  displayMode: MapDisplayMode;
  onDisplayModeChange: (m: MapDisplayMode) => void;
  scenario: ScenarioMode;
  onScenarioChange: (s: ScenarioMode) => void;
  alertRegionCount: number;
  onRefreshGee: () => void;
  onInstallPwa: () => void;
  onOpenAdmin: () => void;
  onOpenEvaluation: () => void;
  onOpenAlertsTab: () => void;
}

export const HeaderBar: React.FC<HeaderBarProps> = ({
  sourceMode,
  forecastDate,
  cacheInfo,
  refreshing,
  canInstallPwa,
  leadDays,
  onLeadDaysChange,
  modelMode,
  onModelModeChange,
  profile,
  onProfileChange,
  displayMode,
  onDisplayModeChange,
  scenario,
  onScenarioChange,
  alertRegionCount,
  onRefreshGee,
  onInstallPwa,
  onOpenAdmin,
  onOpenEvaluation,
  onOpenAlertsTab,
}) => {
  const badgeClass =
    sourceMode === 'LIVE_GEE'
      ? 'status-badge badge-live'
      : sourceMode === 'DISCONNECTED'
        ? 'status-badge badge-error'
        : 'status-badge badge-demo';
  const badgeText =
    sourceMode === 'LIVE_GEE'
      ? 'LIVE GEE'
      : sourceMode === 'DISCONNECTED'
        ? 'MẤT KẾT NỐI'
        : 'CHẾ ĐỘ DEMO';

  return (
    <header className="header-bar">
      <div className="brand-group">
        <div className="brand-icon">
          <Flame size={20} />
        </div>
        <div>
          <div className="brand-title">Cảnh báo sớm nguy cơ cháy rừng — Đà Lạt, Lâm Đồng</div>
          <div className="brand-sub">
            <span className={badgeClass}>{badgeText}</span>
            <span>
              Lưới 500 m · Ngày dự báo: <strong>{forecastDate || '—'}</strong>
              {cacheInfo && (
                <> · {cacheInfo.hit ? `Cache (${cacheInfo.age_minutes}p)` : `Cập nhật ${cacheInfo.cached_at_ict}`}</>
              )}
            </span>
          </div>
        </div>
      </div>

      <div className="controls-row">
        {/* Chọn ngày dự báo 0..3 */}
        <div className="pill-group" title="Chọn khung dự báo 1–3 ngày">
          {[
            { d: 0, label: 'Hôm nay' },
            { d: 1, label: '+1 ngày' },
            { d: 2, label: '+2 ngày' },
            { d: 3, label: '+3 ngày' },
          ].map((item) => (
            <button
              key={item.d}
              type="button"
              className={`pill-btn ${leadDays === item.d ? 'active' : ''}`}
              onClick={() => onLeadDaysChange(item.d)}
            >
              {item.label}
            </button>
          ))}
        </div>

        {/* Chuyển lớp lưới 500 m / Xã-Phường */}
        <div className="pill-group" title="Đơn vị hiển thị cảnh báo">
          <button
            type="button"
            className={`pill-btn ${displayMode === 'grid' ? 'active' : ''}`}
            onClick={() => onDisplayModeChange('grid')}
          >
            Lưới 500 m
          </button>
          <button
            type="button"
            className={`pill-btn ${displayMode === 'ward' ? 'active' : ''}`}
            onClick={() => onDisplayModeChange('ward')}
          >
            Xã / Phường
          </button>
        </div>

        {/* Mô hình */}
        <select
          aria-label="Chọn mô hình"
          className="select-control"
          value={modelMode}
          onChange={(e) => onModelModeChange(e.target.value as ModelMode)}
        >
          <option value="combined">Mô hình: Kết hợp (Nesterov + RF)</option>
          <option value="nesterov">Mô hình: Nesterov (Nền)</option>
          <option value="rf">Mô hình: Random Forest (Xác suất)</option>
        </select>

        {/* Ngưỡng Nesterov */}
        <select
          aria-label="Chọn bộ ngưỡng Nesterov"
          className="select-control"
          value={profile}
          onChange={(e) => onProfileChange(e.target.value as NesterovProfile)}
        >
          <option value="standard">Ngưỡng gốc (mưa ≥ 3mm)</option>
          <option value="vietnam">Hiệu chỉnh VN (mưa ≥ 5mm)</option>
        </select>

        {/* Kiểm thử sự cố (Giai đoạn 6) */}
        <select
          aria-label="Mô phỏng sự cố dữ liệu"
          className="select-control"
          value={scenario}
          onChange={(e) => onScenarioChange(e.target.value as ScenarioMode)}
          title="Kiểm thử trường hợp thiếu dữ liệu, mây dày, mất kết nối"
        >
          <option value="normal">Dữ liệu: Bình thường</option>
          <option value="heavy_cloud">Kiểm thử: Mây dày S2</option>
          <option value="missing_weather">Kiểm thử: Thiếu thời tiết GFS</option>
          <option value="gee_disconnected">Kiểm thử: Mất kết nối GEE</option>
        </select>

        <button
          type="button"
          className="action-btn"
          onClick={onRefreshGee}
          disabled={refreshing}
          title="Bỏ qua cache đĩa và truy vấn mới nhất từ Google Earth Engine"
        >
          <RefreshCw size={14} />
          {refreshing ? 'Đang làm mới...' : 'Làm mới GEE'}
        </button>

        <button type="button" className="action-btn" onClick={onOpenEvaluation}>
          <BarChart3 size={14} />
          Đánh giá ML
        </button>

        <button type="button" className="action-btn" onClick={onOpenAdmin} title="Cấu hình ranh giới tiểu khu & ngưỡng Kiểm lâm">
          <Settings size={14} />
          Quản trị
        </button>

        {canInstallPwa && (
          <button
            type="button"
            className="action-btn"
            style={{ background: '#0f766e', borderColor: '#14b8a6' }}
            onClick={onInstallPwa}
            title="Cài đặt thành ứng dụng trên điện thoại / máy tính"
          >
            <Download size={14} />
            Cài App
          </button>
        )}

        <button type="button" className="action-btn primary" onClick={onOpenAlertsTab}>
          <Bell size={14} />
          Cấp IV–V ({alertRegionCount})
        </button>
      </div>
    </header>
  );
};
