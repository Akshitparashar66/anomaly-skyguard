import { severityStyle, type Severity } from '../lib/theme'

export default function SeverityBadge({ severity, variant = 'soft', className = '' }:
  { severity: Severity; variant?: 'soft' | 'solid'; className?: string }) {
  const s = severityStyle(severity)
  const look = variant === 'solid' ? s.solid : `ring-1 ring-inset ${s.soft}`
  return (
    <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-[11px]
                      font-semibold ${look} ${className}`}>
      {severity}
    </span>
  )
}
