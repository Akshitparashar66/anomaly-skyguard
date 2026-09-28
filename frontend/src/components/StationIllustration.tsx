/** A generic automatic weather station: mast, solar panel, radiation shield
 *  and rain gauge. Illustrative only -- the same drawing for every station. */
export default function StationIllustration({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 128 96" className={className} role="img" aria-label="Automatic weather station">
      <defs>
        <linearGradient id="sg-sky" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#dbeafe" />
          <stop offset="1" stopColor="#f8fafc" />
        </linearGradient>
        <linearGradient id="sg-panel" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#1e3a8a" />
          <stop offset="1" stopColor="#334155" />
        </linearGradient>
      </defs>
      <rect width="128" height="96" fill="url(#sg-sky)" />
      <ellipse cx="96" cy="22" rx="14" ry="5" fill="#fff" opacity="0.9" />
      <ellipse cx="86" cy="24" rx="9" ry="4" fill="#fff" opacity="0.9" />
      <rect y="80" width="128" height="16" fill="#cbd5c0" />
      <rect y="80" width="128" height="2" fill="#b5c2a8" />

      {/* mast and lightning rod */}
      <rect x="61" y="14" width="3" height="68" fill="#94a3b8" />
      <rect x="62" y="6" width="1" height="9" fill="#64748b" />
      <rect x="55" y="80" width="15" height="3" rx="1" fill="#64748b" />

      {/* solar panel */}
      <rect x="64" y="44" width="10" height="2" fill="#94a3b8" />
      <g transform="translate(72 36) rotate(-18)">
        <rect width="24" height="15" rx="1" fill="url(#sg-panel)" stroke="#e2e8f0" strokeWidth="0.8" />
        <path d="M8 0v15M16 0v15M0 7.5h24" stroke="#94a3b8" strokeWidth="0.5" />
      </g>

      {/* radiation shield with the temperature / humidity sensor */}
      <rect x="44" y="30" width="17" height="2" fill="#94a3b8" />
      {[0, 1, 2, 3, 4].map((k) => (
        <rect key={k} x="36" y={26 + k * 3.2} width="14" height="2.4" rx="1.2" fill="#f8fafc" stroke="#cbd5e1" strokeWidth="0.6" />
      ))}

      {/* logger box */}
      <rect x="56" y="56" width="13" height="15" rx="1.5" fill="#e2e8f0" stroke="#94a3b8" strokeWidth="0.8" />
      <rect x="59" y="59" width="7" height="2" rx="0.5" fill="#64748b" />

      {/* rain gauge */}
      <rect x="28" y="66" width="8" height="15" rx="1" fill="#e2e8f0" stroke="#94a3b8" strokeWidth="0.8" />
      <ellipse cx="32" cy="66" rx="4" ry="1.2" fill="#cbd5e1" />
    </svg>
  )
}
