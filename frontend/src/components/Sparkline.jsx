import { LEVEL_HEX } from '../lib/severity'
import { day } from '../lib/format'

/** 7-day flood-signal bars (0-100). Each bar has a text label so it is readable without colour. */
export default function Sparkline({ days }) {
  const w = 280, h = 70
  const bw = w / days.length
  return (
    <figure>
      <svg viewBox={`0 0 ${w} ${h + 28}`} className="w-full" role="img" aria-label={`Daily flood signal out of 100: ${days.map((d) => `${day(d.date)} ${Math.round(d.probability * 100)}`).join(', ')}`}>
        {days.map((d, i) => {
          const bh = Math.max(2, d.probability * h)
          return (
            <g key={d.date}>
              <rect x={i * bw + 4} y={h - bh} width={bw - 8} height={bh} fill={LEVEL_HEX[d.level]} />
              <text x={i * bw + bw / 2} y={h + 12} textAnchor="middle" fontSize="9" fill="#a0aab8" fontFamily="JetBrains Mono">{Math.round(d.probability * 100)}</text>
              <text x={i * bw + bw / 2} y={h + 24} textAnchor="middle" fontSize="9" fill="#8a94a6">{day(d.date).split(' ').slice(0, 2).join(' ')}</text>
            </g>
          )
        })}
      </svg>
      <figcaption className="label mt-1">Flood signal by day, out of 100</figcaption>
    </figure>
  )
}
