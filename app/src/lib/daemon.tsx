import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { toast } from "sonner"
import { api, CLIENT, type Config, type Control, type DaemonState, type Sensor } from "./api"

type Ctx = {
  state: DaemonState | null
  cfg: Config | null
  error: string | null
  history: Record<string, number[]>
  update: (fn: (c: Config) => void) => void
  switchProfile: (key: string, reset?: boolean) => Promise<void>
  setInteracting: (on: boolean) => void
}
const DaemonContext = createContext<Ctx | null>(null)
const HISTORY = 60

export function DaemonProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<DaemonState | null>(null)
  const [cfg, setCfg] = useState<Config | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [history, setHistory] = useState<Record<string, number[]>>({})
  const cfgRef = useRef<Config | null>(null)
  const lastRev = useRef(-1)
  const saveTimer = useRef<number | null>(null)
  const interacting = useRef(false)
  const forceReload = useRef(false)

  const poll = useCallback(async () => {
    try {
      const s = await api.state()
      setError(null)
      setState(s)
      const external = s.rev !== lastRev.current && s.writer !== CLIENT
      if (!cfgRef.current || forceReload.current || (external && saveTimer.current === null && !interacting.current)) {
        cfgRef.current = s.config
        setCfg(s.config)
        forceReload.current = false
      }
      lastRev.current = s.rev
      setHistory((h) => {
        const n: Record<string, number[]> = { ...h }
        const push = (k: string, v: number | null | undefined) => {
          if (v == null) return
          n[k] = [...(n[k] ?? []), v].slice(-HISTORY)
        }
        s.sensors.forEach((x) => push(x.id, x.value))
        s.fans.forEach((x) => push(x.id, x.rpm))
        push("power:cpu", s.power.cpu)
        push("power:gpu", s.power.gpu0)
        return n
      })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    let alive = true
    let timer: number
    const loop = async () => {
      await poll()
      if (alive) timer = window.setTimeout(loop, Math.max(1, cfgRef.current?.interval ?? 1) * 1000)
    }
    loop()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [poll])

  const flush = useCallback(async () => {
    if (saveTimer.current !== null) {
      clearTimeout(saveTimer.current)
      saveTimer.current = null
      if (cfgRef.current) await api.saveConfig(cfgRef.current).catch((e) => toast.error("Couldn't save", { description: String(e) }))
    }
  }, [])

  const update = useCallback((fn: (c: Config) => void) => {
    if (!cfgRef.current) return
    const next = structuredClone(cfgRef.current)
    fn(next)
    cfgRef.current = next
    setCfg(next)
    if (saveTimer.current !== null) clearTimeout(saveTimer.current)
    saveTimer.current = window.setTimeout(async () => {
      saveTimer.current = null
      try {
        await api.saveConfig(cfgRef.current!)
      } catch (e) {
        toast.error("Couldn't save", { description: String(e) })
      }
    }, 300)
  }, [])

  const switchProfile = useCallback(
    async (key: string, reset = false) => {
      await flush()
      try {
        await api.switchProfile(key, reset)
        forceReload.current = true
        await poll()
        const name = cfgRef.current?.profiles[key]?.name ?? key
        toast.success(reset ? `${name} reset to defaults` : `Switched to ${name}`, { description: "Curves for all fans updated." })
      } catch (e) {
        toast.error("Couldn't switch profile", { description: String(e) })
      }
    },
    [flush, poll],
  )

  const setInteracting = useCallback((on: boolean) => {
    interacting.current = on
  }, [])

  return (
    <DaemonContext.Provider value={{ state, cfg, error, history, update, switchProfile, setInteracting }}>
      {children}
    </DaemonContext.Provider>
  )
}

export function useDaemon() {
  const c = useContext(DaemonContext)
  if (!c) throw new Error("useDaemon outside provider")
  return c
}

// ── helpers ───────────────────────────────────────────────────────────────
export const CPU_CHIPS = ["k10temp", "coretemp", "zenpower"]
export const cpuSensor = (st: DaemonState) =>
  st.sensors.find((x) => x.id === st.primary?.cpu) ??
  st.sensors.find((x) => x.chip === "k10temp" && x.label === "Tctl") ?? st.sensors.find((x) => CPU_CHIPS.includes(x.chip))
/** NVIDIA core or AMD edge temperature (the daemon decides; iGPUs without a fan are never picked). */
export const gpuSensor = (st: DaemonState) =>
  st.sensors.find((x) => x.id === st.primary?.gpu) ?? st.sensors.find((x) => x.chip === "nvidia")
export const isGpu = (kind: Control["kind"]) => kind === "nvidia" || kind === "amdgpu"
export const gpuName = (s: Sensor | undefined) =>
  !s ? "GPU" : s.chip === "amdgpu" ? "AMD Radeon" : s.label.replace(/^NVIDIA GeForce /, "")
export const hottest = (s: Sensor[], pred: (x: Sensor) => boolean) =>
  s.filter((x) => pred(x) && x.value != null).sort((a, b) => b.value! - a.value!)[0]

const CURVE_COLORS: Record<string, string> = { cpu: "--chart-1", gpu: "--chart-2", pump: "--chart-3", ram: "--chart-4", case: "--chart-5" }
export function curveColor(id: string | undefined) {
  if (!id) return "var(--muted-foreground)"
  if (CURVE_COLORS[id]) return `var(${CURVE_COLORS[id]})`
  let h = 0
  for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return `var(--chart-${(h % 5) + 1})`
}

export const displayName = (cfg: Config, id: string, fallback: string) => cfg.names[id] || fallback

/** Readable sensor label: renamed > driver label > chip + device for unlabeled ones (e.g. two "temp1" DIMMs). */
export function sensorLabel(cfg: Config, s: Sensor) {
  if (cfg.names[s.id]) return cfg.names[s.id]
  const dev = s.id.split("@")[1]?.split("/")[0] ?? ""
  if (s.chip === "nvme") return `${dev} · ${s.label}`
  if (!/^temp\d+$/.test(s.label)) return s.label
  return s.chip === "spd5118" ? `DIMM ${dev.split("-").pop()}` : `${s.chip} ${dev}`.trim()
}

/** Dashboard rows: one per motherboard header, GPU fans grouped into one row. */
export type FanGroup = { key: string; ids: string[]; name: string; kind: "hwmon" | "gpu"; controls: Control[] }
export function fanGroups(state: DaemonState, cfg: Config): FanGroup[] {
  const visible = state.controls.filter((c) => !cfg.hidden.includes(c.id))
  const groups: FanGroup[] = visible
    .filter((c) => !isGpu(c.kind))
    .map((c) => ({ key: c.id, ids: [c.id], name: displayName(cfg, c.id, c.label), kind: "hwmon", controls: [c] }))
  const vendors = (["nvidia", "amdgpu"] as const).filter((v) => visible.some((c) => c.kind === v))
  for (const v of vendors) {
    const list = visible.filter((c) => c.kind === v)
    const name = vendors.length > 1 ? (v === "nvidia" ? "NVIDIA GPU fans" : "AMD GPU fans") : "GPU fans"
    groups.push({ key: v, ids: list.map((c) => c.id), name, kind: "gpu", controls: list })
  }
  return groups
}
export function pairedFan(state: DaemonState, cfg: Config, c: Control) {
  const id = cfg.pairs[c.id] ?? c.fan_guess
  return state.fans.find((f) => f.id === id)
}
export const tempTone = (v: number | null | undefined) => (v == null ? "muted" : v >= 85 ? "hot" : v >= 70 ? "warm" : "ok")
