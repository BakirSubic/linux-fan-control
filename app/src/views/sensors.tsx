import { CircuitBoard, Cpu, Eye, EyeOff, Gpu, HardDrive, MemoryStick, Thermometer } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Sparkline } from "@/components/sparkline"
import type { Config, DaemonState, Sensor } from "@/lib/api"
import { CPU_CHIPS, sensorLabel, useDaemon } from "@/lib/daemon"
import { TempBadge } from "./dashboard"

const GROUPS: { name: string; icon: typeof Cpu; color: string; match: (s: Sensor) => boolean }[] = [
  { name: "CPU", icon: Cpu, color: "var(--chart-1)", match: (s) => CPU_CHIPS.includes(s.chip) },
  { name: "GPU", icon: Gpu, color: "var(--chart-2)", match: (s) => s.chip === "nvidia" || s.chip === "amdgpu" },
  { name: "Memory", icon: MemoryStick, color: "var(--chart-4)", match: (s) => s.chip === "spd5118" },
  { name: "Storage", icon: HardDrive, color: "var(--chart-3)", match: (s) => s.chip === "nvme" },
  { name: "Motherboard", icon: CircuitBoard, color: "var(--chart-5)", match: (s) => s.chip.startsWith("nct") || s.chip.startsWith("it87") },
  { name: "Other", icon: Thermometer, color: "var(--muted-foreground)", match: () => true },
]

export function Sensors() {
  const { state, cfg, history, update } = useDaemon() as ReturnType<typeof useDaemon> & { state: DaemonState; cfg: Config }
  const seen = new Set<string>()
  const grouped = GROUPS.map((g) => {
    // skip motherboard inputs that read 0 or nonsense (unconnected thermistors)
    const list = state.sensors.filter((s) => !seen.has(s.id) && g.match(s) && !(s.value != null && (s.value <= 5 || s.value > 120)))
    state.sensors.filter((s) => g.match(s)).forEach((s) => seen.add(s.id))
    return { ...g, list }
  }).filter((g) => g.list.length)

  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Sensors</h1>
        <p className="text-sm text-muted-foreground">Every temperature on this PC. Hidden sensors also disappear from pickers.</p>
      </div>
      <Card className="gap-0 overflow-hidden py-0">
        <Table>
          <TableHeader>
            <TableRow><TableHead className="pl-4">Sensor</TableHead><TableHead>Source</TableHead><TableHead>Value</TableHead>
              <TableHead>Last minute</TableHead><TableHead>Status</TableHead><TableHead className="w-12" /></TableRow>
          </TableHeader>
          <TableBody>
            {grouped.map((g) => [
              <TableRow key={g.name} className="bg-muted/40 hover:bg-muted/40">
                <TableCell colSpan={6} className="h-8 pl-4 text-xs font-medium text-muted-foreground">
                  <span className="inline-flex items-center gap-2"><g.icon className="size-3.5" />{g.name}</span>
                </TableCell>
              </TableRow>,
              ...g.list.map((s) => {
                const hidden = cfg.hidden.includes(s.id)
                return (
                  <TableRow key={s.id} className={hidden ? "opacity-45" : undefined}>
                    <TableCell className="pl-4 font-medium">{sensorLabel(cfg, s)}</TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">{s.chip}</TableCell>
                    <TableCell className="font-semibold tabular-nums">{s.value == null ? "—" : `${s.value.toFixed(1)}°C`}</TableCell>
                    <TableCell><Sparkline data={history[s.id] ?? []} color={g.color} height={24} fill={false} className="!w-[120px]" /></TableCell>
                    <TableCell><TempBadge v={s.value} /></TableCell>
                    <TableCell>
                      <Button variant="ghost" size="icon" className="size-7 text-muted-foreground" title={hidden ? "Show" : "Hide"}
                        onClick={() => update((n) => { n.hidden = hidden ? n.hidden.filter((x) => x !== s.id) : [...n.hidden, s.id] })}>
                        {hidden ? <EyeOff /> : <Eye />}
                      </Button>
                    </TableCell>
                  </TableRow>
                )
              }),
            ])}
          </TableBody>
        </Table>
      </Card>
    </>
  )
}
