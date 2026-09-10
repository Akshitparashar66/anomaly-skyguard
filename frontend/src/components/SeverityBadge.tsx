import { severityColor, type Severity } from '../lib/theme'

export default function SeverityBadge({ severity, className = '' }:
  { severity: Severity; className?: string }) {
  const t = severityColor(severity)
  return (
    <span className={`inline-flex items-center gap-1.5 rounded border border-current/20
                      px-2 py-0.5 text-[11px] font-medium ${t.bg} ${t.text} ${className}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${t.dot}`} />
      {severity}
    </span>
  )
}
