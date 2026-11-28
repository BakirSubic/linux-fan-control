import { useEffect, useState } from "react"
import { useTheme } from "@/lib/theme"
import { LayoutGrid, ShieldAlert } from "lucide-react"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { getAutostart, setAutostart } from "@/lib/api"
import type { Config } from "@/lib/api"
import { useDaemon } from "@/lib/daemon"

function Row({ title, desc, children }: { title: string; desc: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4 border-t py-3.5 first:border-t-0">
      <div><div className="font-medium">{title}</div><div className="text-xs text-muted-foreground">{desc}</div></div>
      {children}
    </div>
  )
}

export function Settings() {
  const { cfg, update } = useDaemon() as ReturnType<typeof useDaemon> & { cfg: Config }
  const { theme, setTheme } = useTheme()
  const [autostart, setAuto] = useState<boolean | null>(null)
  useEffect(() => { getAutostart().then(setAuto) }, [])

  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
        <p className="text-sm text-muted-foreground">App and safety preferences.</p>
      </div>
      <div className="grid items-start gap-3 lg:grid-cols-2">
        <Card className="gap-0 py-0">
          <CardHeader className="px-5 pt-5"><CardTitle>General</CardTitle><CardDescription>How the app starts and looks.</CardDescription></CardHeader>
          <CardContent className="px-5 pb-3 pt-2">
            <Row title="Open at login" desc={autostart === null ? "Only available in the desktop app" : "Starts hidden in the tray"}>
              <Switch disabled={autostart === null} checked={!!autostart} onCheckedChange={async (v) => { await setAutostart(v); setAuto(v) }} />
            </Row>
            <Row title="Theme" desc="Follow the system, or force light or dark">
              <Select value={theme} onValueChange={setTheme}>
                <SelectTrigger size="sm" className="w-32"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="system">System</SelectItem><SelectItem value="light">Light</SelectItem><SelectItem value="dark">Dark</SelectItem></SelectContent>
              </Select>
            </Row>
            <Row title="Update interval" desc="How often sensors are read and fans adjusted (seconds)">
              <Input type="number" min={0.5} max={10} step={0.5} className="h-8 w-20" defaultValue={cfg.interval}
                onChange={(e) => { const v = Number(e.target.value); if (v >= 0.5) update((n) => { n.interval = v }) }} />
            </Row>
          </CardContent>
        </Card>

        <Card className="gap-0 py-0">
          <CardHeader className="px-5 pt-5">
            <CardTitle>Panic protection</CardTitle>
            <CardDescription>All fans go to 100% if a limit holds for 3 seconds.</CardDescription>
            <CardAction><ShieldAlert className="size-4 text-muted-foreground" /></CardAction>
          </CardHeader>
          <CardContent className="px-5 pb-3 pt-2">
            <Row title="CPU limit (°C)" desc="Most modern CPUs boost to ~95°C by design, so keep this above that">
              <Input type="number" min={70} max={115} className="h-8 w-20" defaultValue={cfg.panic.cpu}
                onChange={(e) => update((n) => { n.panic.cpu = Number(e.target.value) })} />
            </Row>
            <Row title="GPU limit (°C)" desc="Checked against NVIDIA core / AMD edge temperature (max operating ≈ 90°C)">
              <Input type="number" min={60} max={97} className="h-8 w-20" defaultValue={cfg.panic.gpu}
                onChange={(e) => update((n) => { n.panic.gpu = Number(e.target.value) })} />
            </Row>
          </CardContent>
        </Card>

        <Card className="gap-0 py-0 lg:col-span-2">
          <CardHeader className="px-5 pt-5">
            <CardTitle>Desktop widget</CardTitle>
            <CardDescription>Right-click the desktop or a panel → <b className="font-medium text-foreground">Add or Manage Widgets</b> → search “Fan Control”. Right-click the widget → Configure to pick the card or compact style.</CardDescription>
            <CardAction><LayoutGrid className="size-4 text-muted-foreground" /></CardAction>
          </CardHeader>
          <CardContent className="pb-5" />
        </Card>
      </div>
    </>
  )
}
