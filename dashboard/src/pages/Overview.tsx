import { Provenance } from '../components/Provenance'
import { ServiceMap } from '../components/ServiceMap'
import { SloCards } from '../components/SloCards'
import { TrafficChart } from '../components/TrafficChart'
import type { HealthSource } from '../lib/healthSource'
import { useHealth } from '../lib/useHealth'

export function Overview({ source }: { source: HealthSource }) {
  const health = useHealth(source)

  return (
    <div>
      <h1 className="text-2xl font-semibold text-white">Overview</h1>
      <p className="mt-2 max-w-2xl text-slate-400">
        Every service coloured by its health against the SLOs (p95 under 300 ms, errors under 1 %), and who calls whom in
        the last 15 minutes.
      </p>
      <div className="mt-6 space-y-6">
        {health.status === 'loading' && <p className="text-slate-400">Loading…</p>}
        {health.status === 'error' && (
          <p role="alert" className="rounded-lg border border-rose-400/30 bg-rose-400/10 px-4 py-3 text-rose-200" title={health.message}>
            The health snapshot could not be loaded.
          </p>
        )}
        {health.status === 'ready' && (
          <>
            <Provenance provenance={health.snapshot.provenance} />
            <SloCards snapshot={health.snapshot} />
            <ServiceMap snapshot={health.snapshot} />
            <TrafficChart snapshot={health.snapshot} />
          </>
        )}
      </div>
    </div>
  )
}
