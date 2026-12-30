import type {
  AlertHistoryItem,
  AlertPreviewPayload,
  EvaluationPayload,
  ForecastPayload,
  ModelMode,
  NesterovProfile,
  ScenarioMode,
} from './types';

async function fetchWithColdStartRetry(url: string, init?: RequestInit, retries = 2): Promise<Response> {
  let lastRes: Response | null = null;
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const res = await fetch(url, init);
      if (res.ok || ![502, 503, 504].includes(res.status)) {
        return res;
      }
      lastRes = res;
    } catch (err) {
      if (attempt === retries) throw err;
    }
    // Chờ máy chủ Render Free thức dậy sau chế độ ngủ đông rồi tự gọi lại
    await new Promise((r) => setTimeout(r, 3500 * (attempt + 1)));
  }
  return lastRes!;
}

export async function fetchForecast(params: {
  leadDays: number;
  model: ModelMode;
  profile: NesterovProfile;
  scenario: ScenarioMode;
}): Promise<ForecastPayload> {
  const qs = new URLSearchParams({
    lead_days: String(params.leadDays),
    model: params.model,
    profile: params.profile,
    scenario: params.scenario,
  });
  const res = await fetchWithColdStartRetry(`/api/forecast?${qs.toString()}`);
  if (!res.ok) throw new Error(`Lỗi API dự báo (${res.status}) — máy chủ có thể đang khởi động lại, hãy bấm F5 sau vài giây.`);
  return res.json();
}

export async function refreshForecastFromGee(params: {
  leadDays: number;
  model: ModelMode;
  profile: NesterovProfile;
}): Promise<ForecastPayload> {
  const qs = new URLSearchParams({
    lead_days: String(params.leadDays),
    model: params.model,
    profile: params.profile,
  });
  const res = await fetchWithColdStartRetry(`/api/forecast/refresh?${qs.toString()}`, { method: 'POST' });
  if (!res.ok) throw new Error(`Làm mới GEE thất bại (${res.status})`);
  return res.json();
}

export async function fetchEvaluation(): Promise<EvaluationPayload> {
  const res = await fetch('/api/evaluation');
  if (!res.ok) throw new Error(`Lỗi API đánh giá (${res.status})`);
  return res.json();
}

export async function fetchAlertPreview(params: {
  leadDays: number;
  model: ModelMode;
  profile: NesterovProfile;
  scenario: ScenarioMode;
}): Promise<AlertPreviewPayload> {
  const qs = new URLSearchParams({
    lead_days: String(params.leadDays),
    model: params.model,
    profile: params.profile,
    scenario: params.scenario,
  });
  const res = await fetch(`/api/alerts/preview?${qs.toString()}`);
  if (!res.ok) throw new Error(`Lỗi API cảnh báo (${res.status})`);
  return res.json();
}

export async function fetchAlertHistory(): Promise<AlertHistoryItem[]> {
  const res = await fetch('/api/alerts/history');
  if (!res.ok) return [];
  const data = await res.json();
  return data.items ?? [];
}

export async function sendAlert(params: {
  leadDays: number;
  model: ModelMode;
  profile: NesterovProfile;
  dryRun: boolean;
}) {
  const res = await fetch('/api/alerts/send', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      lead_days: params.leadDays,
      model_mode: params.model,
      nesterov_profile: params.profile,
      channels: ['telegram', 'email'],
      dry_run: params.dryRun,
    }),
  });
  if (!res.ok) throw new Error(`Gửi cảnh báo thất bại (${res.status})`);
  return res.json();
}
