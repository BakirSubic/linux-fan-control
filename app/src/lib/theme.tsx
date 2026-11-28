import { createContext, useContext, useEffect, useState, type ReactNode } from "react"

type Theme = "light" | "dark" | "system"
type Ctx = { theme: Theme; resolvedTheme: "light" | "dark"; setTheme: (t: string) => void }
const ThemeContext = createContext<Ctx>({ theme: "dark", resolvedTheme: "dark", setTheme: () => {} })
const KEY = "fan-control-theme"
const media = () => window.matchMedia("(prefers-color-scheme: dark)")

function read(): Theme {
  const forced = new URLSearchParams(location.search).get("theme")  // e.g. ?theme=light (not saved)
  if (forced === "light" || forced === "dark") return forced
  try {
    const v = localStorage.getItem(KEY)
    return v === "light" || v === "dark" || v === "system" ? v : "dark"
  } catch {
    return "dark"
  }
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(read)
  const [systemDark, setSystemDark] = useState(() => media().matches)
  useEffect(() => {
    const m = media()
    const on = (e: MediaQueryListEvent) => setSystemDark(e.matches)
    m.addEventListener("change", on)
    return () => m.removeEventListener("change", on)
  }, [])
  const resolvedTheme = theme === "system" ? (systemDark ? "dark" : "light") : theme
  useEffect(() => {
    const root = document.documentElement
    root.classList.remove("light", "dark")
    root.classList.add(resolvedTheme)
    root.style.colorScheme = resolvedTheme
  }, [resolvedTheme])
  const setTheme = (t: string) => {
    const v = (["light", "dark", "system"].includes(t) ? t : "dark") as Theme
    setThemeState(v)
    try { localStorage.setItem(KEY, v) } catch { /* private mode: theme just won't persist */ }
  }
  return <ThemeContext.Provider value={{ theme, resolvedTheme, setTheme }}>{children}</ThemeContext.Provider>
}

export const useTheme = () => useContext(ThemeContext)
