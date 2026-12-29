import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Bell, ClipboardCheck, Crosshair, Layers } from 'lucide-react';
import { fetchForecast, refreshForecastFromGee } from './api';
import { AdminSettingsModal } from './components/AdminSettingsModal';
import { AlertsPanel } from './components/AlertsPanel';
import { CellInspector } from './components/CellInspector';
import { DataFreshnessBar } from './components/DataFreshnessBar';
import { EvaluationModal } from './components/EvaluationModal';
import { FieldReportsPanel } from './components/FieldReportsPanel';
import { HeaderBar } from './components/HeaderBar';
import { RiskMap } from './components/RiskMap';
import type {
  ForecastPayload,
  GridCell,
  MapDisplayMode,
  ModelMode,
  NesterovProfile,
  ScenarioMode,
  WardSummary,
} from './types';

export default function App() {
  const [leadDays, setLeadDays] = useState<number>(1);
  const [modelMode, setModelMode] = useState<ModelMode>('combined');
  const [profile, setProfile] = useState<NesterovProfile>('standard');
  const [displayMode, setDisplayMode] = useState<MapDisplayMode>('grid');
  const [scenario, setScenario] = useState<ScenarioMode>('normal');

  const [forecast, setForecast] = useState<ForecastPayload | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [fetchError, setFetchError] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<'inspector' | 'wards' | 'alerts' | 'reports'>('inspector');
  const [selectedCell, setSelectedCell] = useState<GridCell | null>(null);
  const [focusTarget, setFocusTarget] = useState<{ lat: number; lon: number; zoom?: number } | null>(null);
  const [evalOpen, setEvalOpen] = useState<boolean>(false);
  const [adminOpen, setAdminOpen] = useState<boolean>(false);
  const [installPrompt, setInstallPrompt] = useState<any>(null);

  useEffect(() => {
    const handler = (e: Event) => {
      e.preventDefault();
      setInstallPrompt(e);
    };
    window.addEventListener('beforeinstallprompt', handler);
    return () => window.removeEventListener('beforeinstallprompt', handler);
  }, []);

  const handleInstallPwa = useCallback(async () => {
    if (!installPrompt) return;
    installPrompt.prompt();
    await installPrompt.userChoice;
    setInstallPrompt(null);
  }, [installPrompt]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setFetchError(null);

    fetchForecast({ leadDays, model: modelMode, profile, scenario })
      .then((data) => {
        if (!active) return;
        setForecast(data);
        // Tự chọn ô có nguy cơ cao nhất để người dùng thấy ngay bảng giải thích
        if (data.cells.length > 0) {
          const sorted = [...data.cells].sort(
            (a, b) => (b.nesterov_p ?? -1) - (a.nesterov_p ?? -1),
          );
          setSelectedCell(sorted[0]);
        } else {
          setSelectedCell(null);
        }
      })
      .catch((err) => {
        if (!active) return;
        setFetchError(String(err));
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [leadDays, modelMode, profile, scenario]);

  const handleSelectCell = useCallback((cell: GridCell) => {
    setSelectedCell(cell);
    setActiveTab('inspector');
  }, []);

  const handleSelectWard = useCallback(
    (ward: WardSummary) => {
      setFocusTarget({ lat: ward.lat, lon: ward.lon, zoom: 13 });
      if (forecast) {
        const wardCells = forecast.cells
          .filter((c) => c.ward_id === ward.ward_id)
          .sort((a, b) => (b.nesterov_p ?? -1) - (a.nesterov_p ?? -1));
        if (wardCells.length > 0) {
          setSelectedCell(wardCells[0]);
          setActiveTab('inspector');
        }
      }
    },
    [forecast],
  );

  const handleRefreshGee = useCallback(async () => {
    setRefreshing(true);
    setFetchError(null);
    setScenario('normal');
    try {
      const data = await refreshForecastFromGee({ leadDays, model: modelMode, profile });
      setForecast(data);
      if (data.cells.length > 0) {
        const sorted = [...data.cells].sort((a, b) => (b.nesterov_p ?? -1) - (a.nesterov_p ?? -1));
        setSelectedCell(sorted[0]);
      }
    } catch (err) {
      setFetchError(String(err));
    } finally {
      setRefreshing(false);
    }
  }, [leadDays, modelMode, profile]);

  const alertRegions =
    forecast?.wards.filter(
      (w) =>
        (w.risk_level !== null && w.risk_level >= 4) ||
        (w.max_risk_level !== null && w.max_risk_level >= 4 && w.alert_cells_iv_v >= 2),
    ) ?? [];

  const bannerMessage = fetchError || forecast?.error_message || forecast?.freshness.warning;
  const isDangerBanner = Boolean(
    fetchError ||
      forecast?.status === 'ERROR_DISCONNECTED' ||
      forecast?.status === 'NO_DATA_WEATHER' ||
      forecast?.status === 'DEGRADED_CLOUD',
  );

  return (
    <div className="app-shell">
      <HeaderBar
        sourceMode={forecast?.source_mode ?? 'DEMO_SIMULATED'}
        forecastDate={forecast?.forecast_date ?? ''}
        cacheInfo={forecast?.cache_info}
        refreshing={refreshing}
        canInstallPwa={Boolean(installPrompt)}
        leadDays={leadDays}
        onLeadDaysChange={setLeadDays}
        modelMode={modelMode}
        onModelModeChange={setModelMode}
        profile={profile}
        onProfileChange={setProfile}
        displayMode={displayMode}
        onDisplayModeChange={setDisplayMode}
        scenario={scenario}
        onScenarioChange={setScenario}
        alertRegionCount={alertRegions.length}
        onRefreshGee={handleRefreshGee}
        onInstallPwa={handleInstallPwa}
        onOpenAdmin={() => setAdminOpen(true)}
        onOpenEvaluation={() => setEvalOpen(true)}
        onOpenAlertsTab={() => setActiveTab('alerts')}
      />

      {bannerMessage && (
        <div className={`notice-banner ${isDangerBanner ? 'danger' : 'info'}`}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7 }}>
            <AlertTriangle size={15} />
            {bannerMessage}
          </span>
          {loading && <span style={{ fontWeight: 700 }}>Đang cập nhật...</span>}
        </div>
      )}

      <main className="workspace-grid">
        <RiskMap
          forecast={forecast}
          displayMode={displayMode}
          selectedCellId={selectedCell?.cell_id ?? null}
          focusTarget={focusTarget}
          onSelectCell={handleSelectCell}
          onSelectWard={handleSelectWard}
        />

        <aside className="side-drawer">
          <div className="drawer-tabs">
            <button
              type="button"
              className={`drawer-tab ${activeTab === 'inspector' ? 'active' : ''}`}
              onClick={() => setActiveTab('inspector')}
            >
              <Crosshair size={13} /> Giải thích ô
            </button>
            <button
              type="button"
              className={`drawer-tab ${activeTab === 'wards' ? 'active' : ''}`}
              onClick={() => setActiveTab('wards')}
            >
              <Layers size={13} /> Xã / Phường ({forecast?.wards.length ?? 0})
            </button>
            <button
              type="button"
              className={`drawer-tab ${activeTab === 'alerts' ? 'active' : ''}`}
              onClick={() => setActiveTab('alerts')}
            >
              <Bell size={13} /> Cảnh báo ({alertRegions.length})
            </button>
            <button
              type="button"
              className={`drawer-tab ${activeTab === 'reports' ? 'active' : ''}`}
              onClick={() => setActiveTab('reports')}
            >
              <ClipboardCheck size={13} /> Thực địa
            </button>
          </div>

          <div className="drawer-body">
            {activeTab === 'inspector' && <CellInspector cell={selectedCell} />}

            {activeTab === 'wards' && (
              <div>
                <div style={{ fontSize: 12, color: '#64748b', marginBottom: 10 }}>
                  Gộp từ ô lưới 500 m theo 16 xã/phường & tiểu khu rừng TP. Đà Lạt. Bấm vào từng khu vực để phóng bản đồ.
                </div>
                {forecast?.wards.map((w) => (
                  <div key={w.ward_id} className="ward-row" onClick={() => handleSelectWard(w)}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <div>
                        <div style={{ fontWeight: 700, fontSize: 13 }}>{w.ward_name}</div>
                        <div style={{ fontSize: 11, color: '#64748b' }}>
                          {w.sub_compartment} · {w.total_cells} ô rừng
                        </div>
                      </div>
                      <span
                        style={{
                          background: w.risk_color,
                          color: '#fff',
                          borderRadius: 7,
                          padding: '3px 8px',
                          fontSize: 11.5,
                          fontWeight: 800,
                        }}
                      >
                        Cấp {w.risk_roman}
                      </span>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: '#475569', marginTop: 6 }}>
                      <span>Ô ≥ IV: <strong>{w.alert_cells_iv_v}</strong></span>
                      <span>P max: <strong>{w.max_nesterov_p !== null ? Math.round(w.max_nesterov_p) : 'N/A'}</strong></span>
                      <span>NDMI: <strong>{w.mean_ndmi !== null ? w.mean_ndmi.toFixed(2) : 'Mây'}</strong></span>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {activeTab === 'alerts' && (
              <AlertsPanel
                leadDays={leadDays}
                modelMode={modelMode}
                profile={profile}
                scenario={scenario}
              />
            )}

            {activeTab === 'reports' && <FieldReportsPanel selectedCell={selectedCell} />}
          </div>
        </aside>
      </main>

      <DataFreshnessBar
        freshness={forecast?.freshness ?? null}
        disclaimer={
          forecast?.disclaimer ??
          'Công cụ hỗ trợ dự báo điều kiện dễ cháy, không thay thế cảnh báo chính thức của Kiểm lâm.'
        }
      />

      <EvaluationModal open={evalOpen} onClose={() => setEvalOpen(false)} />
      <AdminSettingsModal
        open={adminOpen}
        onClose={() => setAdminOpen(false)}
        onConfigUpdated={handleRefreshGee}
      />
    </div>
  );
}
