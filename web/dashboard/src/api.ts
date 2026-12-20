const base = import.meta.env.VITE_API_BASE ?? "";

async function get<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(base + path, { ...init, headers: { Accept: "application/json" } });
  if (!res.ok) throw new Error(`${path}: ${res.status}`);
  return (await res.json()) as T;
}

export type Session = {
  ID: string;
  ProjectPath: string;
  Mode: string;
  Status: string;
  StartedAt?: string;
  FinishedAt?: string | null;
};

export type SensorRow = {
  id: number;
  run_id: string;
  sensor: string;
  status: "passed" | "failed" | "skipped" | string;
  duration_ms: number;
  output_path?: string | null;
  created_at: string;
};

export type Cost = {
  total_usd: number;
  by_agent?: { agent: string; cost_usd: number; input_tokens: number; output_tokens: number }[];
};

export type RuntimeRow = {
  id: string;
  binary: string;
  available: boolean;
  version?: string;
  selected: boolean;
};

export type ContainerRow = {
  ID: string;
  Name: string;
  Image: string;
  Status: string;
  State: string;
  CreatedAt: string;
};

export type ImageRow = {
  id: string;
  repository: string;
  tag: string;
  size_bytes: number;
  created_at: string;
};

export type InstallRow = {
  name: string;
  description: string;
  category: string;
  binary: string;
  installed: boolean;
};

export type RunSummary = {
  id: string;
  stage: string;
  agent?: string;
  status: string;
  latency_ms?: number;
  estimated_cost_usd?: number;
};
export type SensorResult = { ID: string; Sensor: string; Status: string; DurationMs: number; OutputPath?: string };
export type DesignPage = { id: string; path: string; title: string; components?: string[]; interactions?: string[] };
export type RoadmapPhase = { name: string; goal: string; features?: string[] };

export const api = {
  health: () => get<{ ok: boolean; root: string; time: string }>("/api/health"),
  runtime: () =>
    get<{ runtime: string | null; binary: string; version: string; source: string }>("/api/runtime"),
  runtimes: () => get<RuntimeRow[]>("/api/runtimes"),
  containers: (all = false) => get<ContainerRow[]>(`/api/containers?all=${all}`),
  images: () => get<ImageRow[]>("/api/images"),
  install: () => get<InstallRow[]>("/api/install"),
  secretsNames: () => get<Record<string, string[]>>("/api/secrets/names"),
  sessions: (limit = 100) => get<Session[]>(`/api/sessions?limit=${limit}`),
  session: (id: string) =>
    get<{ session_id: string; runs: RunSummary[] }>(`/api/sessions/${encodeURIComponent(id)}`),
  run: (id: string) => get<{ run_id: string; sensors: SensorResult[] }>(`/api/runs/${encodeURIComponent(id)}`),
  sensors: () => get<SensorRow[]>("/api/sensors"),
  agents: () => get<{ agent_id: string; score: number; last_certified: string }[]>("/api/agents"),
  memory: () =>
    get<{ id: string; scope: string; kind: string; content: string; confidence: number; updated_at: string }[]>(
      "/api/memory",
    ),
  cost: () => get<Cost>("/api/cost"),
  logs: (tail = 100) => get<{ lines: string[] }>(`/api/logs?tail=${tail}`),
  profile: () => get<unknown>("/api/profile"),
  design: () => get<{ source?: string; pages?: DesignPage[]; components?: unknown[] }>("/api/design"),
  roadmap: () => get<{ phases?: RoadmapPhase[] }>("/api/roadmap"),
  toggles: () => get<Record<string, unknown>>("/api/toggles"),
  features: () => get<Record<string, unknown>>("/api/features"),
};
