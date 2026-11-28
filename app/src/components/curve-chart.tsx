import { useId, useRef, useState } from "react"
import type { Point } from "@/lib/api"

const W = 640, H = 280, PL = 40, PR = 14, PT = 12, PB = 28, X0 = 20, X1 = 100
const cx = (t: number) => PL + ((t - X0) / (X1 - X0)) * (W - PL - PR)
const cy = (p: number) => PT + (1 - p / 100) * (H - PT - PB)
const ix = (x: number) => X0 + ((x - PL) / (W - PL - PR)) * (X1 - X0)
const iy = (y: number) => (1 - (y - PT) / (H - PT - PB)) * 100

export function interp(points: Point[], x: number) {
  const p = [...points].sort((a, b) => a[0] - b[0])
  if (!p.length) return 100
  if (x <= p[0][0]) return p[0][1]
  for (let i = 1; i < p.length; i++)
    if (x <= p[i][0]) return p[i - 1][1] + ((p[i][1] - p[i - 1][1]) * (x - p[i - 1][0])) / (p[i][0] - p[i - 1][0] || 1)
  return p[p.length - 1][1]
}

export function CurveChart({ points, color, temp, out, editable = false, onChange, onDragState }: {
  points: Point[]
  color: string
  temp?: number | null
  out?: number | null
  editable?: boolean
  onChange?: (p: Point[]) => void
  onDragState?: (dragging: boolean) => void
}) {
  const gid = "cg" + useId().replace(/:/g, "")
  const svg = useRef<SVGSVGElement>(null)
  const [drag, setDrag] = useState<number | null>(null)
  const pts = [...points].sort((a, b) => a[0] - b[0])
  const ext: Point[] = pts.length ? [[X0, pts[0][1]], ...pts, [X1, pts[pts.length - 1][1]]] : []
  const line = ext.map(([t, v], i) => `${i ? "L" : "M"}${cx(t).toFixed(1)} ${cy(v).toFixed(1)}`).join("")

  const toSvg = (e: React.PointerEvent | React.MouseEvent) => {
    const s = svg.current!
    const p = s.createSVGPoint()
    p.x = e.clientX; p.y = e.clientY
    return p.matrixTransform(s.getScreenCTM()!.inverse())
  }
  const move = (e: React.PointerEvent) => {
    if (drag === null || !onChange) return
    const p = toSvg(e)
    const lo = drag > 0 ? pts[drag - 1][0] + 1 : X0
    const hi = drag < pts.length - 1 ? pts[drag + 1][0] - 1 : X1
    const next = pts.map((q) => [...q] as Point)
    next[drag] = [Math.round(Math.max(lo, Math.min(hi, ix(p.x)))), Math.round(Math.max(0, Math.min(100, iy(p.y))))]
    onChange(next)
  }
  const end = () => { if (drag !== null) { setDrag(null); onDragState?.(false) } }
  const add = (e: React.MouseEvent) => {
    if (!editable || !onChange || (e.target as Element).classList.contains("pt")) return
    const p = toSvg(e), t = Math.round(ix(p.x))
    if (t < X0 || t > X1 || pts.some((q) => q[0] === t)) return
    onChange([...pts, [t, Math.round(Math.max(0, Math.min(100, iy(p.y))))] as Point].sort((a, b) => a[0] - b[0]))
  }

  const grid = []
  for (let v = 0; v <= 100; v += 25)
    grid.push(
      <g key={"y" + v}>
        <line x1={PL} x2={W - PR} y1={cy(v)} y2={cy(v)} stroke="var(--border)" strokeDasharray="3 3" />
        <text x={PL - 8} y={cy(v) + 4} textAnchor="end" fontSize={11} fill="var(--muted-foreground)">{v}%</text>
      </g>,
    )
  for (let t = X0; t <= X1; t += 10)
    grid.push(<text key={"x" + t} x={cx(t)} y={H - 8} textAnchor="middle" fontSize={11} fill="var(--muted-foreground)">{t}°</text>)

  const showLive = temp != null && out != null
  const lx = showLive ? cx(Math.max(X0, Math.min(X1, temp!))) : 0
  return (
    <svg ref={svg} viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full select-none overflow-visible touch-none"
      onPointerMove={move} onPointerUp={end} onPointerLeave={end} onDoubleClick={add}>
      <defs>
        <linearGradient id={gid} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity={0.35} />
          <stop offset="1" stopColor={color} stopOpacity={0} />
        </linearGradient>
      </defs>
      {grid}
      {ext.length > 0 && <>
        <path d={`${line}L${cx(X1)} ${cy(0)}L${cx(X0)} ${cy(0)}Z`} fill={`url(#${gid})`} />
        <path d={line} fill="none" stroke={color} strokeWidth={2.25} strokeLinejoin="round" />
      </>}
      {showLive && <>
        <line x1={lx} x2={lx} y1={PT} y2={H - PB} stroke="var(--foreground)" strokeOpacity={0.25} strokeDasharray="4 4" />
        <circle cx={lx} cy={cy(out!)} r={9} fill={color} opacity={0.18} />
        <circle cx={lx} cy={cy(out!)} r={4.5} fill={color} stroke="var(--background)" strokeWidth={2} />
      </>}
      {pts.map(([t, v], i) => (
        <circle key={i} className="pt" cx={cx(t)} cy={cy(v)} r={editable ? (drag === i ? 7 : 6) : 4}
          fill={drag === i ? color : "var(--background)"} stroke={color} strokeWidth={2}
          style={{ cursor: editable ? (drag === i ? "grabbing" : "grab") : "default" }}
          onPointerDown={(e) => {
            if (!editable || e.button !== 0) return
            (e.target as Element).setPointerCapture(e.pointerId)
            setDrag(i); onDragState?.(true)
          }}
          onContextMenu={(e) => {
            if (!editable || !onChange) return
            e.preventDefault()
            if (pts.length > 2) onChange(pts.filter((_, j) => j !== i))
          }}>
          <title>{`${t}°C → ${v}%`}</title>
        </circle>
      ))}
    </svg>
  )
}
