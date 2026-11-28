import { useEffect, useState } from "react"
import { useTheme } from "@/lib/theme"
import { Fan, LayoutDashboard, Moon, PanelLeft, SlidersHorizontal, Spline, Sun, Thermometer } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { cn } from "@/lib/utils"
import { useDaemon } from "@/lib/daemon"
import { Dashboard } from "@/views/dashboard"
import { Curves } from "@/views/curves"
import { Sensors } from "@/views/sensors"
import { Settings } from "@/views/settings"

type View = "dashboard" | "curves" | "sensors" | "settings"
type NavItem = { id: View; label: string; icon: typeof LayoutDashboard }
const NAV: { group: string; items: NavItem[] }[] = [
  { group: "Overview", items: [
    { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
    { id: "curves", label: "Curves", icon: Spline },
    { id: "sensors", label: "Sensors", icon: Thermometer },
  ] },
  { group: "App", items: [{ id: "settings", label: "Settings", icon: SlidersHorizontal }] },
]

const VIEWS: View[] = ["dashboard", "curves", "sensors", "settings"]
const viewFromHash = (): View => {
  const h = location.hash.slice(1) as View
  return VIEWS.includes(h) ? h : "dashboard"
}

export default function App() {
  const [view, setView] = useState<View>(viewFromHash)
  useEffect(() => {
    const on = () => setView(viewFromHash())
    window.addEventListener("hashchange", on)
    return () => window.removeEventListener("hashchange", on)
  }, [])
  useEffect(() => { if (location.hash.slice(1) !== view) history.replaceState(null, "", "#" + view) }, [view])
  const [collapsed, setCollapsed] = useState(false)
  const { state, cfg, error, switchProfile } = useDaemon()
  const { resolvedTheme, setTheme } = useTheme()
  const owned = state?.controls.filter((c) => c.owned).length ?? 0
  const counts: Record<string, number | undefined> = { curves: cfg ? Object.keys(cfg.curves).length : undefined, sensors: state?.sensors.length }
  const title = NAV.flatMap((g) => g.items).find((i) => i.id === view)!.label

  return (
    <div className={cn("grid h-full", collapsed ? "grid-cols-[60px_1fr]" : "grid-cols-[240px_1fr]")}>
      <aside className="flex min-w-0 flex-col border-r bg-sidebar p-3">
        <div className="flex items-center gap-2.5 px-1.5 pb-3.5 pt-1.5">
          <div className="grid size-8 shrink-0 place-items-center rounded-lg bg-primary text-primary-foreground"><Fan className="size-[18px]" /></div>
          {!collapsed && <div className="min-w-0">
            <div className="font-semibold leading-tight">Fan Control</div>
            <div className="truncate text-xs text-muted-foreground">{state?.controls.length ?? 0} fans · {state?.sensors.length ?? 0} sensors</div>
          </div>}
        </div>
        {NAV.map((g) => (
          <div key={g.group}>
            {!collapsed && <div className="px-2 pb-1 pt-3 text-xs font-medium text-muted-foreground">{g.group}</div>}
            <nav className="flex flex-col gap-0.5">
              {g.items.map((it) => (
                <button key={it.id} onClick={() => setView(it.id)} title={it.label}
                  className={cn("flex h-9 items-center gap-2.5 rounded-md px-2.5 text-sm font-medium text-foreground/80 transition-colors hover:bg-accent hover:text-foreground",
                    view === it.id && "bg-accent text-foreground", collapsed && "justify-center px-0")}>
                  <it.icon className="size-4 shrink-0" />
                  {!collapsed && <>{it.label}{counts[it.id] != null && <span className="ml-auto text-xs text-muted-foreground">{counts[it.id]}</span>}</>}
                </button>
              ))}
            </nav>
          </div>
        ))}
        <div className="mt-auto">
          {!collapsed ? (
            <div className="rounded-lg border bg-background p-3">
              <div className="flex items-center gap-2 text-sm font-medium">
                <span className={cn("size-2 rounded-full", error ? "bg-hot" : state?.panic ? "bg-hot" : state?.dry ? "bg-warm" : "bg-ok pulse-ok")} />
                {error ? "Daemon offline" : state?.panic ? "Panic: fans at 100%" : state?.dry ? "Read-only mode" : `Controlling ${owned} fan${owned === 1 ? "" : "s"}`}
              </div>
              <div className="mt-1 text-xs text-muted-foreground">
                {error ? "Start it with: sudo systemctl start fan-control" : state?.panic ? state.panic_why
                  : cfg ? `Panic at CPU ${cfg.panic.cpu}° / GPU ${cfg.panic.gpu}°` : "Connecting…"}
              </div>
            </div>
          ) : (
            <div className="grid place-items-center py-2"><span className={cn("size-2 rounded-full", error || state?.panic ? "bg-hot" : "bg-ok pulse-ok")} /></div>
          )}
        </div>
      </aside>

      <section className="flex min-w-0 flex-col overflow-hidden">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b px-5">
          <Button variant="ghost" size="icon" className="size-8" onClick={() => setCollapsed((c) => !c)} title="Toggle sidebar"><PanelLeft /></Button>
          <Separator orientation="vertical" className="!h-4" />
          <div className="flex items-center gap-2 text-sm"><span className="text-muted-foreground">Fan Control</span><span className="text-muted-foreground">/</span><span>{title}</span></div>
          <div className="flex-1" />
          {cfg && (
            <Tabs value={cfg.active_profile} onValueChange={(v) => switchProfile(v)}>
              <TabsList>
                {Object.entries(cfg.profiles).map(([k, p]) => <TabsTrigger key={k} value={k} className="px-3">{p.name}</TabsTrigger>)}
              </TabsList>
            </Tabs>
          )}
          <Button variant="ghost" size="icon" className="size-8" title="Toggle theme"
            onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}>
            {resolvedTheme === "dark" ? <Sun /> : <Moon />}
          </Button>
        </header>
        <main className="flex flex-1 flex-col gap-4 overflow-auto p-5">
          {!state || !cfg ? <Connecting error={error} /> : (
            view === "dashboard" ? <Dashboard /> : view === "curves" ? <Curves /> : view === "sensors" ? <Sensors /> : <Settings />
          )}
        </main>
      </section>
    </div>
  )
}

function Connecting({ error }: { error: string | null }) {
  return (
    <div className="grid flex-1 place-items-center">
      <div className="max-w-sm text-center">
        <Fan className={cn("mx-auto mb-3 size-8 text-muted-foreground", !error && "spin-fan")} style={{ animationDuration: "2s" }} />
        <div className="font-medium">{error ? "Can't reach the fan control daemon" : "Connecting…"}</div>
        {error && <p className="mt-1 text-sm text-muted-foreground">{error}. It runs as the <code className="font-mono">fan-control</code> system service on port 8765.</p>}
      </div>
    </div>
  )
}
