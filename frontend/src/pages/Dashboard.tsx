import { useState } from 'react'
import StationMap from '../components/StationMap'
import { useLive } from '../lib/useLive'

export default function Dashboard() {
  const live = useLive()
  const [selected, setSelected] = useState<string | null>(null)
  return (
    <div className="h-[70vh] p-4">
      <StationMap stations={live.stations} health={{}}
                  selected={selected} onSelect={setSelected} />
    </div>
  )
}
