import { useState } from "react"
import { ChevronDown, Cpu, Droplet, Fan as FanIcon, Gpu, HardDrive, MemoryStick } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { CurveChart, interp } from "@/components/curve-chart"
import { Sparkline } from "@/components/sparkline"
import { cn } from "@/lib/utils"
import type { Config, Control, ControlCfg, DaemonState, Mode } from "@/lib/api"
import { cpuSensor, curveColor, displayName, fanGroups, gpuSensor, hottest, pairedFan, sensorLabel, tempTone, useDaemon, type FanGroup } from "@/lib/daemon"

export function TempBadge({ v }: { v: number | null | undefined }) {
  const tone = tempTone(v)
  const label = tone === "hot" ? "Hot" : tone === "warm" ? "Warm" : tone === "ok" ? "Normal" : "—"
  return (
    <Badge variant="outline" className={cn("gap-1.5 rounded-full",
      tone === "ok" && "border-ok/25 bg-ok/10 text-ok", tone === "warm" && "border-warm/25 bg-warm/10 text-warm", tone === "hot" && "border-hot/25 bg-hot/10 text-hot")}>
      <span className="size-1.5 rounded-full bg-current" />{label}
    </Badge>
  )
}

function Stat({ label, icon: Icon, value, sub, color, data }: {
  label: string; icon: typeof Cpu; value: number | null | undefined; sub: string; color: string; data: number[]
}) {
  return (
    <Card className="gap-0 overflow-hidden py-0">
      <CardContent className="px-4 pt-4">
        <div className="flex items-center justify-between text-sm font-medium text-muted-foreground">{label}<Icon className="size-4" /></div>
        <div className="mt-1.5 text-[28px] font-semibold leading-tight tracking-tight tabular-nums">
          {value == null ? "—" : value.toFixed(1)}<span className="ml-0.5 text-[15px] font-medium text-muted-foreground">°C</span>
        </div>
        <div className="mt-1 flex items-center justify-between gap-2">
          <span className="truncate text-xs text-muted-foreground">{sub}</span><TempBadge v={value} />
        </div>
      </CardContent>
      <Sparkline data={data} color={color} className="mt-1.5" />
    </Card>
  )
}

const iconFor = (g: FanGroup) => (g.kind === "nvidia" ? Gpu : /pump/i.test(g.name) ? Droplet : FanIcon)

function modeText(cfg: Config, cc: ControlCfg, kind: Control["kind"]) {
  if (cc.mode === "auto") return kind === "nvidia" ? "Auto · NVIDIA driver" : "Auto · BIOS"
  if (cc.mode === "manual") return `Manual · ${cc.manual ?? 50}%`
  return `Curve · ${cfg.curves[cc.curve ?? ""]?.name ?? "missing"}`
}

function FanRow({ g, selected, onSelect }: { g: FanGroup; selected: boolean; onSelect: () => void }) {
  const { state, cfg } = useDaemon() as { state: DaemonState; cfg: Config }
  const c = g.controls[0]
  const cc = cfg.controls[c.id] ?? { mode: "auto" }
  const pct = c.percent ?? 0
  const rpms = g.controls.map((x) => pairedFan(state, cfg, x)?.rpm ?? null)
  const zero = g.kind === "nvidia" && cc.mode === "curve" && pct < 1
  const Icon = iconFor(g)
  const spin = Icon === FanIcon && (rpms[0] ?? 0) > 0
  const sub = g.kind === "nvidia" ? `${g.controls.length} fans` : c.id.split("/").pop()
  return (
    <button onClick={onSelect}
      className={cn("grid w-full grid-cols-[36px_minmax(0,1fr)_130px_64px] items-center gap-3 rounded-lg px-3 py-2.5 text-left transition-colors hover:bg-muted/50", selected && "bg-muted/80 hover:bg-muted/80")}>
      <div className="grid size-9 place-items-center rounded-lg border bg-background">
        <Icon className={cn("size-4", spin && "spin-fan")} style={spin ? { animationDuration: `${Math.max(0.35, 3 - pct / 40)}s` } : undefined} />
      </div>
      <div className="min-w-0">
        <div className="truncate font-medium">{g.name}</div>
        <div className="truncate text-xs text-muted-foreground">{modeText(cfg, cc, g.kind)} · {sub}</div>
      </div>
      <div className="flex items-center gap-2">
        {zero ? <Badge variant="secondary">Zero RPM</Badge> : <>
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-secondary">
            <div className="h-full rounded-full transition-[width] duration-700" style={{ width: `${pct}%`, background: cc.mode === "curve" ? curveColor(cc.curve) : "var(--muted-foreground)" }} />
          </div>
          <span className="w-8 text-right text-xs tabular-nums">{Math.round(pct)}%</span>
        </>}
      </div>
      <div className="text-right font-medium tabular-nums">
        {rpms[0] ?? "—"}
        <small className="block text-[11px] font-normal text-muted-foreground">{rpms.length > 1 && g.kind !== "nvidia" ? `${rpms[1]} rpm` : "rpm"}</small>
      </div>
    </button>
  )
}

function DetailCard({ g }: { g: FanGroup }) {
  const { state, cfg, update } = useDaemon() as ReturnType<typeof useDaemon> & { state: DaemonState; cfg: Config }
  const [advanced, setAdvanced] = useState(false)
  const c = g.controls[0]
  const cc: ControlCfg = cfg.controls[c.id] ?? { mode: "auto" }
  const setAll = (fn: (x: ControlCfg) => void) => update((n) => {
    for (const id of g.ids) { n.controls[id] ??= { mode: "auto" }; fn(n.controls[id]) }
  })
  const setMode = (m: Mode) => setAll((x) => {
    x.mode = m
    if (m === "manual") x.manual ??= 50
    if (m === "curve" && !(x.curve && n_has(x.curve))) x.curve = g.kind === "nvidia" && cfg.curves.gpu ? "gpu" : cfg.curves.case ? "case" : Object.keys(cfg.curves)[0]
  })
  const n_has = (k: string) => k in cfg.curves
  const curve = cc.mode === "curve" ? cfg.curves[cc.curve ?? ""] : undefined
  const cs = state.curve_state[cc.curve ?? ""] ?? {}

  return (
    <Card className="gap-0 py-0">
      <CardHeader className="px-5 pt-5">
        <CardTitle>{g.name}{curve ? ` · ${curve.name} curve` : ""}</CardTitle>
        <CardDescription>
          {cc.mode === "auto" ? (g.kind === "nvidia" ? "The NVIDIA driver controls these fans." : "The BIOS controls this fan.")
            : cc.mode === "manual" ? "Fixed speed." : curve?.type === "mix" ? `Mix · ${curve.func ?? "max"} of ${(curve.curves ?? []).map((k) => cfg.curves[k]?.name).join(", ")}`
            : curve ? `${(curve.sensors ?? []).map((s) => { const x = state.sensors.find((y) => y.id === s); return x ? sensorLabel(cfg, x) : s }).join(", ")} · ${cfg.profiles[cfg.active_profile]?.name} profile` : "Pick a curve."}
        </CardDescription>
        <CardAction>
          <Tabs value={cc.mode} onValueChange={(v) => setMode(v as Mode)}>
            <TabsList className="h-8">
              {(["auto", "manual", "curve"] as Mode[]).map((m) => <TabsTrigger key={m} value={m} className="px-2.5 text-xs capitalize">{m}</TabsTrigger>)}
            </TabsList>
          </Tabs>
        </CardAction>
      </CardHeader>

      <CardContent className="px-5 pb-4 pt-4">
        {cc.mode === "manual" && (
          <div className="flex items-center gap-4 py-6">
            <Slider value={[cc.manual ?? 50]} min={0} max={100} step={1} onValueChange={([v]) => setAll((x) => { x.manual = v })} className="flex-1" />
            <span className="w-12 text-right text-lg font-semibold tabular-nums">{cc.manual ?? 50}%</span>
          </div>
        )}
        {cc.mode === "curve" && (
          <>
            <div className="mb-3 flex items-center gap-2">
              <span className="text-sm text-muted-foreground">Curve</span>
              <Select value={cc.curve} onValueChange={(v) => setAll((x) => { x.curve = v })}>
                <SelectTrigger size="sm" className="w-48"><SelectValue placeholder="Choose a curve" /></SelectTrigger>
                <SelectContent>{Object.entries(cfg.curves).map(([k, v]) => <SelectItem key={k} value={k}>{v.name}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            {curve?.type === "graph" && (
              <CurveChart points={curve.points ?? []} color={curveColor(cc.curve)} temp={cs.input ?? cs.live} out={cs.out ?? (cs.live != null ? interp(curve.points ?? [], cs.live) : null)} />
            )}
            {curve?.type === "mix" && <MixBars ids={curve.curves ?? []} />}
            {curve?.type === "flat" && <div className="py-6 text-sm text-muted-foreground">Flat curve at {curve.value ?? 50}%.</div>}
          </>
        )}
        {cc.mode === "auto" && <div className="py-6 text-sm text-muted-foreground">Switch to Curve or Manual to take over. Panic protection still applies.</div>}

        <button onClick={() => setAdvanced((a) => !a)} className="mt-2 flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
          <ChevronDown className={cn("size-3.5 transition-transform", advanced && "rotate-180")} />Name, pairing & limits
        </button>
        {advanced && (
          <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
            {g.kind !== "nvidia" && <>
              <label className="col-span-2 flex items-center gap-3"><span className="w-24 text-muted-foreground">Name</span>
                <Input className="h-8" defaultValue={displayName(cfg, c.id, c.label)} onChange={(e) => update((n) => { if (e.target.value.trim()) n.names[c.id] = e.target.value; else delete n.names[c.id] })} /></label>
              <label className="col-span-2 flex items-center gap-3"><span className="w-24 text-muted-foreground">Paired fan</span>
                <Select value={cfg.pairs[c.id] ?? c.fan_guess} onValueChange={(v) => update((n) => { n.pairs[c.id] = v })}>
                  <SelectTrigger size="sm" className="flex-1"><SelectValue /></SelectTrigger>
                  <SelectContent>{state.fans.map((f) => <SelectItem key={f.id} value={f.id}>{displayName(cfg, f.id, f.label)} · {f.rpm ?? "—"} rpm</SelectItem>)}</SelectContent>
                </Select></label>
            </>}
            {(["min", "max", "offset"] as const).map((k) => (
              <label key={k} className="flex items-center gap-3"><span className="w-24 capitalize text-muted-foreground">{k} %</span>
                <Input type="number" className="h-8 w-20" defaultValue={cc[k] ?? (k === "max" ? 100 : 0)}
                  onChange={(e) => setAll((x) => { x[k] = Number(e.target.value) })} /></label>
            ))}
            {g.kind === "nvidia" && <p className="col-span-2 text-xs text-muted-foreground">Below the GPU curve's first step the NVIDIA driver takes over, so the fans can stop at idle. When controlled, the card's minimum is {c.minmax[0]}%.</p>}
          </div>
        )}
        {c.error && <p className="mt-2 text-xs text-destructive">{c.error}</p>}
      </CardContent>

      {cc.mode === "curve" && curve?.type === "graph" && (
        <div className="grid grid-cols-3 border-t text-sm">
          {[["Temperature", cs.live != null ? `${cs.live.toFixed(1)}°C` : "—"], ["Target speed", cs.out != null ? `${Math.round(cs.out)}%` : "—"],
            ["Hysteresis · smoothing", `${curve.hysteresis ?? 0}° · ${curve.smoothing ?? 0}s`]].map(([k, v], i) => (
            <div key={k} className={cn("px-5 py-3", i && "border-l")}><div className="text-xs text-muted-foreground">{k}</div><div className="text-base font-semibold tabular-nums">{v}</div></div>
          ))}
        </div>
      )}
    </Card>
  )
}

export function MixBars({ ids }: { ids: string[] }) {
  const { state, cfg } = useDaemon() as { state: DaemonState; cfg: Config }
  const rows = ids.filter((k) => cfg.curves[k]).map((k) => ({ k, v: state.curve_state[k]?.out ?? 0 }))
  const mx = Math.max(0, ...rows.map((r) => r.v))
  const lead = rows.find((r) => r.v === mx)
  return (
    <div className="py-2">
      {rows.map((r) => (
        <div key={r.k} className="grid grid-cols-[96px_1fr_44px] items-center gap-3 py-2">
          <span className="truncate text-sm font-medium">{cfg.curves[r.k].name}</span>
          <div className="h-2 overflow-hidden rounded-full bg-secondary">
            <div className="h-full rounded-full transition-[width] duration-700" style={{ width: `${r.v}%`, background: curveColor(r.k), opacity: r.v === mx ? 1 : 0.35 }} />
          </div>
          <span className={cn("text-right text-sm tabular-nums", r.v === mx && "font-semibold")}>{Math.round(r.v)}%</span>
        </div>
      ))}
      {lead && <p className="mt-2 text-xs text-muted-foreground">{cfg.curves[lead.k].name} is in charge right now → {Math.round(mx)}%.</p>}
    </div>
  )
}

export function Dashboard() {
  const { state, cfg, history } = useDaemon() as { state: DaemonState; cfg: Config; history: Record<string, number[]> }
  const groups = fanGroups(state, cfg)
  const [sel, setSel] = useState<string | null>(null)
  const selected = groups.find((g) => g.key === sel) ?? groups[0]
  const cpu = cpuSensor(state.sensors), gpu = gpuSensor(state.sensors)
  const ram = hottest(state.sensors, (s) => s.chip === "spd5118")
  const nvme = hottest(state.sensors, (s) => s.chip === "nvme" && s.label === "Composite")
  const w = (k: string) => (state.power[k] != null ? ` · ${Math.round(state.power[k]!)} W` : "")
  const busy = (cpu?.value ?? 0) > 75 || (gpu?.value ?? 0) > 65

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
          <p className="text-sm text-muted-foreground">{state.panic ? `Panic: ${state.panic_why}. All fans at 100%.` : busy ? "Under load. Fans are ramping up." : "Idle. Everything is quiet."}</p>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="CPU" icon={Cpu} value={cpu?.value} sub={`${cpu?.label ?? "CPU"}${w("cpu")}`} color="var(--chart-1)" data={cpu ? history[cpu.id] ?? [] : []} />
        <Stat label="GPU" icon={Gpu} value={gpu?.value} sub={`${gpu?.label.replace(/^NVIDIA GeForce /, "") ?? "GPU"}${w("gpu0")}`} color="var(--chart-2)" data={gpu ? history[gpu.id] ?? [] : []} />
        <Stat label="Memory" icon={MemoryStick} value={ram?.value} sub="Hottest DIMM" color="var(--chart-4)" data={ram ? history[ram.id] ?? [] : []} />
        <Stat label="Storage" icon={HardDrive} value={nvme?.value} sub="NVMe (hottest drive)" color="var(--chart-3)" data={nvme ? history[nvme.id] ?? [] : []} />
      </div>
      <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
        <Card className="gap-0 py-0">
          <CardHeader className="px-5 pt-5"><CardTitle>Fans</CardTitle>
            <CardDescription>{groups.filter((g) => g.kind === "hwmon").length} motherboard headers · {state.controls.filter((c) => c.kind === "nvidia").length} GPU fans · click a fan for details</CardDescription></CardHeader>
          <CardContent className="px-2 pb-2.5 pt-2">
            {groups.map((g) => <FanRow key={g.key} g={g} selected={selected?.key === g.key} onSelect={() => setSel(g.key)} />)}
          </CardContent>
        </Card>
        {selected && <DetailCard key={selected.key} g={selected} />}
      </div>
    </>
  )
}
