import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { ThemeProvider } from "@/lib/theme"
import "./index.css"
import App from "./App"
import { DaemonProvider } from "./lib/daemon"
import { Toaster } from "@/components/ui/sonner"

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <DaemonProvider>
        <App />
        <Toaster position="bottom-right" />
      </DaemonProvider>
    </ThemeProvider>
  </StrictMode>,
)
