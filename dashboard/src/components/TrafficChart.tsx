import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { statusOf } from '../lib/health'
import type { HealthSnapshot } from '../types/health'
import { STATUS_COLOURS } from './status'

// Requests per second by service at the snapshot's moment. (A line over time needs a time series; neither source has
// one: `serviceHealth` answers the current moment, and the live page redraws these bars every 15 s.)
export function TrafficChart({ snapshot }: { snapshot: HealthSnapshot }) {
  const data = snapshot.services.map((s) => ({ name: s.name.replace('-service', ''), rps: s.requestsPerSecond ?? 0, fill: STATUS_COLOURS[statusOf(s)].border }))  // a `fill` in the data colours its bar
  return (
    <div className="h-64 rounded-lg border border-slate-800 bg-slate-900 p-4">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
          <CartesianGrid stroke="var(--color-slate-800)" vertical={false} />
          <XAxis dataKey="name" stroke="var(--color-slate-400)" tick={{ fontSize: 12 }} />
          <YAxis stroke="var(--color-slate-400)" tick={{ fontSize: 12 }} unit=" /s" />
          <Tooltip cursor={{ fill: 'var(--color-slate-800)' }} contentStyle={{ background: 'var(--color-slate-900)', border: '1px solid var(--color-slate-700)' }} formatter={(v) => [`${Number(v).toFixed(1)} req/s`, 'requests']} />
          <Bar dataKey="rps" radius={[4, 4, 0, 0]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}
