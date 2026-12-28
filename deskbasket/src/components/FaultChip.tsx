import { useFault } from '../data/bridge'
import { showClock } from '../lib/time'
import { MODE } from '../mode'
import { Badge } from './ui/badge'

// Is the bad release out? In the live shop it is only the replay's, which can't touch the real one: then it says so
export function FaultChip() {
  const fault = useFault()
  if (MODE === 'live') return <Badge variant={fault === null ? 'open' : 'attention'}>{fault === null ? 'OpsPilot replay: no fault' : 'OpsPilot replay: fault phase'}</Badge>
  return fault === null ? <Badge variant="open">Fault: none</Badge> : <Badge variant="attention">{`Fault: active since ${showClock(fault.startedAt)}`}</Badge>
}
