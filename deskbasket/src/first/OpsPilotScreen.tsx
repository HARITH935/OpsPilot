import { cn } from '../lib/cn'

// Where the four services stand in the picture, and who calls whom
const SERVICES = [
  { name: 'gateway', x: 26, y: 118 },
  { name: 'orders', x: 122, y: 118 },
  { name: 'stock', x: 218, y: 70 },
  { name: 'payments', x: 218, y: 166 },
]
const CALLS = ['M94 135h28', 'M190 128c18 0 10-41 28-41', 'M190 142c18 0 10 41 28 41']

// A small drawn picture of OpsPilot: the shop's services, and beside them what it found and the two answers. While the
// fault is in, the service that has it stands out in the picture as well
export function OpsPilotScreen({ broken }: { broken: boolean }) {
  return (
    <svg viewBox="0 0 480 270" aria-hidden="true" className="aspect-[16/9] rounded-card border border-deep-teal">
      <path d="M0 40h480" className="stroke-deep-teal" />
      <circle cx="26" cy="20" r="8" className="fill-lagoon" />
      <Lines at={[44, 17]} widths={[62]} className="fill-white" />
      {[196, 248, 300, 352].map((x) => (
        <Lines key={x} at={[x, 17]} widths={[36]} className="fill-deep-teal" />
      ))}
      {CALLS.map((d, index) => (
        <path key={d} d={d} fill="none" strokeWidth="2" className={broken && index === 0 ? 'stroke-rust-tint' : 'stroke-mist-blue'} strokeDasharray={broken && index === 0 ? '4 4' : undefined} />
      ))}
      {SERVICES.map(({ name, x, y }) => {
        const itHasIt = broken && name === 'orders'
        return (
          <g key={name}>
            <rect x={x} y={y} width="68" height="34" rx="8" strokeWidth="2" className={itHasIt ? 'fill-rust stroke-rust-tint' : 'fill-deep-teal stroke-lagoon'} />
            <text x={x + 34} y={y + 21.5} textAnchor="middle" fontSize="12" fontWeight="700" className="fill-white">
              {name}
            </text>
          </g>
        )
      })}
      <rect x="312" y="62" width="146" height="146" rx="10" className="fill-deep-teal" />
      <Lines at={[326, 78]} widths={[84]} className={broken ? 'fill-rust-tint' : 'fill-white'} />
      <Lines at={[326, 98]} widths={[118, 104, 112, 70]} className="fill-mist-blue opacity-60" />
      <rect x="326" y="170" width="62" height="24" rx="6" className="fill-lagoon" />
      <rect x="396" y="170" width="48" height="24" rx="6" fill="none" className="stroke-mist-blue" />
      <Pulse broken={broken} />
    </svg>
  )
}

function Lines({ at: [x, y], widths, className }: { at: [number, number]; widths: number[]; className: string }) {
  return (
    <g className={className}>
      {widths.map((width, index) => (
        <rect key={index} x={x} y={y + index * 14} width={width} height="6" rx="3" />
      ))}
    </g>
  )
}

// Requests over time: calm, or with a jump that begins when the fault did
function Pulse({ broken }: { broken: boolean }) {
  const line = broken ? 'M26 240h176l10-14 12 22 12-26 12 22 12-18 14 14h184' : 'M26 240h120l8-5 8 8 8-3h288'
  return <path d={line} fill="none" strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" className={cn(broken ? 'stroke-rust-tint' : 'stroke-lagoon')} />
}
