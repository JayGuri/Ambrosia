export default function Briefing({ b }) {
  if (!b) return null
  return (
    <section aria-label="Briefing" className="border-l-2 border-gold/60 pl-4">
      <p className="label">Briefing{b.source === 'llm' ? ' (AI-edited)' : ''}</p>
      <p className="display mt-1 text-2xl leading-snug">{b.headline}</p>
      <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm text-ivory/85 marker:text-gold">{b.bullets.map((x, i) => <li key={i}>{x}</li>)}</ul>
      {b.caveats?.length > 0 && (
        <div className="mt-4 rounded-sm bg-white/[0.04] p-3">
          <p className="label">Caveats</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-5 text-xs text-mute">{b.caveats.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
      )}
    </section>
  )
}
