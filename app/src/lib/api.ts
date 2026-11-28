import { invoke, isTauri } from "@tauri-apps/api/core"

export const CLIENT = "app-" + Math.random().toString(36).slice(2, 10)

async function request<T>(method: "GET" | "POST", path: string, body?: unknown, client = CLIENT): Promise<T> {
  const payload = body === undefined ? null : JSON.stringify(body)
  if (isTauri()) {
    const text = await invoke<string>("api_request", { method, path, body: payload, client })
    return JSON.parse(text) as T
  }
  const r = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json", "X-Client": client },
    body: payload ?? undefined,
  })
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return (await r.json()) as T
}

export const api = {
  state: () => request<DaemonState>("GET", "/api/state"),
  saveConfig: (cfg: Config) => request("POST", "/api/config", cfg),
  // a different client id so every open UI (including this one) reloads its config
  switchProfile: (name: string, reset = false) => request("POST", "/api/profile", { name, reset }, CLIENT + "-switch"),
}

export async function getAutostart(): Promise<boolean | null> {
  return isTauri() ? invoke<boolean>("get_autostart") : null
}
export async function setAutostart(enabled: boolean) {
  if (isTauri()) await invoke("set_autostart", { enabled })
}

// ── daemon types ──────────────────────────────────────────────────────────
export type Sensor = { id: string; chip: string; label: string; value: number | null }
export type Fan = { id: string; chip: string; label: string; rpm: number | null }
export type Control = {
  id: string
  kind: "hwmon" | "nvidia" | "amdgpu"
  label: string
  fan_guess: string
  percent: number | null
  owned: boolean
  error: string | null
  minmax: [number, number]
}
export type Mode = "auto" | "manual" | "curve"
export type ControlCfg = {
  mode: Mode
  manual?: number
  curve?: string
  min?: number
  max?: number
  offset?: number
  step_up?: number
  step_down?: number
}
export type Point = [number, number]
export type Curve = {
  name: string
  type: "graph" | "mix" | "flat"
  sensors?: string[]
  func?: "max" | "avg" | "min"
  points?: Point[]
  hysteresis?: number
  smoothing?: number
  curves?: string[]
  value?: number
}
export type Profile = { name: string; ramp: { up: number; down: number }; curves: Record<string, Curve> }
export type Config = {
  interval: number
  panic: { cpu: number; gpu: number }
  names: Record<string, string>
  hidden: string[]
  pairs: Record<string, string>
  controls: Record<string, ControlCfg>
  curves: Record<string, Curve>
  profiles: Record<string, Profile>
  active_profile: string
  auto_enable: Record<string, number>
}
export type CurveState = { input?: number | null; out?: number | null; live?: number | null }
export type DaemonState = {
  dry: boolean
  root: boolean
  panic: boolean
  panic_why: string
  rev: number
  writer: string
  power: Record<string, number | null>
  config: Config
  sensors: Sensor[]
  fans: Fan[]
  controls: Control[]
  curve_state: Record<string, CurveState>
  /** main CPU / GPU temperature sensor ids (GPU: NVIDIA core or AMD edge) */
  primary?: { cpu: string | null; gpu: string | null }
}
