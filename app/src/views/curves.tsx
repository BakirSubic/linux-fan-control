import { useState } from "react"
import { Plus, RotateCcw, Trash2, X } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { CurveChart } from "@/components/curve-chart"
import { cn } from "@/lib/utils"
import type { Config, Curve, DaemonState } from "@/lib/api"
import { curveColor, displayName, sensorLabel, useDaemon } from "@/lib/daemon"
import { MixBars } from "./dashboard"

function Field({ label, children, value }: { label: string; children: React.ReactNode; value?: string }) {
  return (
    <div className="grid grid-cols-[110px_1fr_56px] items-center gap-3 border-t py-2.5 first:border-t-0">
      <span className="text-sm text-muted-foreground">{label}</span>
      <div className="min-w-0">{children}</div>
      <span className="text-right text-sm tabular-nums">{value}</span>
    </div>
  )
}

export function Curves() {
  const { state, cfg, update, switchProfile, setInteracting } = useDaemon() as ReturnType<typeof useDaemon> & { state: DaemonState; cfg: Config }
  const ids = Object.keys(cfg.curves)
  const [sel, setSel] = useState(ids[0])
  const id = cfg.curves[sel] ? sel : ids[0]
  const c: Curve | undefined = cfg.curves[id]
  const cs = state.curve_state[id] ?? {}
  const usedBy = (k: string) => Object.entries(cfg.controls).filter(([, v]) => v.mode === "curve" && v.curve === k).map(([cid]) => cid)
  const set = (fn: (x: Curve) => void) => update((n) => fn(n.curves[id]))
  const sensorName = (sid: string) => {
    const s = state.sensors.find((x) => x.id === sid)
    return s ? sensorLabel(cfg, s) : `${sid} (missing)`
  }
  const addCurve = (type: Curve["type"]) => {
    const nid = "c" + Date.now().toString(36)
    const cpu = state.sensors.find((s) => s.chip === "k10temp" && s.label === "Tctl") ?? state.sensors[0]
    update((n) => {
      n.curves[nid] = type === "graph" ? { name: "New curve", type, sensors: cpu ? [cpu.id] : [], func: "max", points: [[30, 30], [60, 50], [80, 100]], hysteresis: 2, smoothing: 2 }
        : type === "mix" ? { name: "New mix", type, curves: [], func: "max" } : { name: "Flat", type, value: 50 }
    })
    setSel(nid)
  }

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Curves</h1>
          <p className="text-sm text-muted-foreground">Editing the <b className="font-medium text-foreground">{cfg.profiles[cfg.active_profile]?.name}</b> profile. Each profile keeps its own curves.</p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => switchProfile(cfg.active_profile, true)}><RotateCcw />Reset profile</Button>
          <Button variant="outline" size="sm" onClick={() => addCurve("mix")}><Plus />Mix</Button>
          <Button size="sm" onClick={() => addCurve("graph")}><Plus />New curve</Button>
        </div>
      </div>

      <div className="grid items-start gap-3 lg:grid-cols-[260px_minmax(0,1fr)]">
        <Card className="gap-0 p-1.5">
          {ids.map((k) => {
            const v = cfg.curves[k], out = state.curve_state[k]?.out, n = usedBy(k).length
            return (
              <button key={k} onClick={() => setSel(k)}
                className={cn("flex w-full items-center gap-3 rounded-lg border border-transparent p-3 text-left hover:bg-muted/50", k === id && "border-border bg-muted/60")}>
                <span className="h-7 w-2.5 shrink-0 rounded" style={{ background: curveColor(k) }} />
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium">{v.name}</div>
                  <div className="truncate text-xs text-muted-foreground">
                    {v.type === "mix" ? `Mix of ${(v.curves ?? []).length}` : v.type === "flat" ? "Flat" : (v.sensors ?? []).map((s) => sensorName(s)).join(", ")} · {n} fan{n === 1 ? "" : "s"}
                  </div>
                </div>
                <span className="text-sm font-semibold tabular-nums">{out == null ? "—" : `${Math.round(out)}%`}</span>
              </button>
            )
          })}
        </Card>

        {c && (
          <Card className="gap-0 py-0">
            <CardHeader className="px-5 pt-5">
              <CardTitle><Input value={c.name} onChange={(e) => set((x) => { x.name = e.target.value })} className="-ml-2 h-8 border-transparent bg-transparent px-2 text-base font-semibold shadow-none hover:border-input dark:bg-transparent focus-visible:border-input md:text-base" /></CardTitle>
              <CardDescription>
                {c.type === "graph" ? "Graph curve" : c.type === "mix" ? "Mix curve" : "Flat curve"} · used by {usedBy(id).map((cid) => displayName(cfg, cid, state.controls.find((x) => x.id === cid)?.label ?? cid)).join(", ") || "nothing"}
              </CardDescription>
              <CardAction className="flex items-center gap-2">
                {c.type === "graph" && cs.live != null && <Badge variant="secondary" className="tabular-nums">{cs.live.toFixed(1)}°C → {Math.round(cs.out ?? 0)}%</Badge>}
                <Button variant="ghost" size="icon" className="size-8 text-muted-foreground" title="Delete curve"
                  onClick={() => { if (confirm(`Delete "${c.name}"? Fans using it will run at 100% until you pick another curve.`)) update((n) => { delete n.curves[id] }) }}>
                  <Trash2 />
                </Button>
              </CardAction>
            </CardHeader>

            {c.type === "graph" && <>
              <CardContent className="px-5 pt-4">
                <CurveChart editable points={c.points ?? []} color={curveColor(id)} temp={cs.input ?? cs.live} out={cs.out}
                  onChange={(p) => set((x) => { x.points = p })} onDragState={setInteracting} />
              </CardContent>
              <CardContent className="px-5 pb-5">
                <p className="mb-2 text-xs text-muted-foreground">Drag points · double-click to add · right-click to remove</p>
                <Field label="Sensors">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {(c.sensors ?? []).map((s, i) => (
                      <Badge key={s} variant="secondary" className="gap-1 pr-1">{sensorName(s)}
                        <button className="rounded p-0.5 hover:bg-background/60" onClick={() => set((x) => { x.sensors!.splice(i, 1) })}><X className="size-3" /></button>
                      </Badge>
                    ))}
                    <Select value="" onValueChange={(v) => set((x) => { if (!x.sensors!.includes(v)) x.sensors!.push(v) })}>
                      <SelectTrigger size="sm" className="h-6 border-dashed px-2 text-xs"><Plus className="size-3" />Add</SelectTrigger>
                      <SelectContent>{state.sensors.map((s) => <SelectItem key={s.id} value={s.id}>{sensorName(s.id)} · {s.value?.toFixed(1)}°</SelectItem>)}</SelectContent>
                    </Select>
                  </div>
                </Field>
                <Field label="Hysteresis" value={`${c.hysteresis ?? 0}°`}>
                  <Slider value={[c.hysteresis ?? 0]} min={0} max={10} step={0.5} onValueChange={([v]) => set((x) => { x.hysteresis = v })} />
                </Field>
                <Field label="Smoothing" value={`${c.smoothing ?? 0}s`}>
                  <Slider value={[c.smoothing ?? 0]} min={0} max={30} step={1} onValueChange={([v]) => set((x) => { x.smoothing = v })} />
                </Field>
                <Field label="Combine">
                  <Select value={c.func ?? "max"} onValueChange={(v) => set((x) => { x.func = v as Curve["func"] })}>
                    <SelectTrigger size="sm" className="w-36"><SelectValue /></SelectTrigger>
                    <SelectContent><SelectItem value="max">Maximum</SelectItem><SelectItem value="avg">Average</SelectItem><SelectItem value="min">Minimum</SelectItem></SelectContent>
                  </Select>
                </Field>
              </CardContent>
            </>}

            {c.type === "mix" && (
              <CardContent className="px-5 pb-5 pt-4">
                <MixBars ids={c.curves ?? []} />
                <Field label="Includes">
                  <div className="flex flex-wrap gap-3">
                    {ids.filter((k) => k !== id).map((k) => (
                      <label key={k} className="flex items-center gap-2 text-sm">
                        <Checkbox checked={(c.curves ?? []).includes(k)} onCheckedChange={(on) => set((x) => {
                          x.curves = on ? [...(x.curves ?? []), k] : (x.curves ?? []).filter((y) => y !== k)
                        })} />{cfg.curves[k].name}
                      </label>
                    ))}
                  </div>
                </Field>
                <Field label="Combine">
                  <Select value={c.func ?? "max"} onValueChange={(v) => set((x) => { x.func = v as Curve["func"] })}>
                    <SelectTrigger size="sm" className="w-36"><SelectValue /></SelectTrigger>
                    <SelectContent><SelectItem value="max">Maximum</SelectItem><SelectItem value="avg">Average</SelectItem><SelectItem value="min">Minimum</SelectItem></SelectContent>
                  </Select>
                </Field>
              </CardContent>
            )}

            {c.type === "flat" && (
              <CardContent className="px-5 pb-5 pt-4">
                <Field label="Speed" value={`${c.value ?? 50}%`}>
                  <Slider value={[c.value ?? 50]} min={0} max={100} step={1} onValueChange={([v]) => set((x) => { x.value = v })} />
                </Field>
              </CardContent>
            )}
          </Card>
        )}
      </div>
    </>
  )
}
