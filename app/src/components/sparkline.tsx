import { useId } from "react"

export function Sparkline({ data, color, height = 44, fill = true, className }: {
  data: number[]; color: string; height?: number; fill?: boolean; className?: string
}) {
  const id = useId().replace(/:/g, "")
  const w = 200
  if (data.length < 2) return <svg className={className} viewBox={`0 0 ${w} ${height}`} style={{ height }} />
  let lo = Math.min(...data), hi = Math.max(...data)
  if (hi - lo < 6) { const m = (hi + lo) / 2; lo = m - 3; hi = m + 3 }
  const xy = data.map((v, i) => [(i / (data.length - 1)) * w, height - 3 - ((v - lo) / (hi - lo)) * (height - 8)])
  const d = xy.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join("")
  return (
    <svg className={className} viewBox={`0 0 ${w} ${height}`} preserveAspectRatio="none" style={{ height, width: "100%", display: "block" }}>
      <defs>
        <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity={0.28} />
          <stop offset="1" stopColor={color} stopOpacity={0} />
        </linearGradient>
      </defs>
      {fill && <path d={`${d}L${w} ${height}L0 ${height}Z`} fill={`url(#${id})`} />}
      <path d={d} fill="none" stroke={color} strokeWidth={1.75} vectorEffect="non-scaling-stroke" />
    </svg>
  )
}
