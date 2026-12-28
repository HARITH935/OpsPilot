import type { ReactNode } from 'react'

// The products, drawn by hand in the shop's colours. Each picture is a few layers on a square of 160, from the back to the
// front. In the grid they lie flat on each other; on the product's page each has its own depth, so the picture can turn.
export interface Layer {
  depth: number // px in front of (or behind) the middle
  thick?: boolean // drawn a few times behind itself, so it has a side when it turns
  art: ReactNode
}

const Keys = () => (
  <>
    {[56, 69, 82].flatMap((y) => Array.from({ length: 10 }, (_, n) => <rect key={`${String(y)}-${String(n)}`} x={22 + n * 11.8} y={y} width="9.6" height="10" rx="2.4" />))}
    <rect x="22" y="95" width="15" height="10" rx="2.4" />
    <rect x="41" y="95" width="75" height="10" rx="2.4" />
    <rect x="120" y="95" width="17.8" height="10" rx="2.4" />
  </>
)

export const PICTURES: Record<string, Layer[]> = {
  // Mechanical Keyboard
  'SKU-1': [
    { depth: 0, thick: true, art: <rect x="12" y="46" width="136" height="69" rx="11" className="fill-deep-teal" /> },
    { depth: 9, art: <g className="fill-white"><Keys /></g> },
  ],
  // Wireless Mouse
  'SKU-2': [
    { depth: 0, thick: true, art: <rect x="47" y="24" width="66" height="112" rx="33" className="fill-abyss" /> },
    { depth: 6, art: <path d="M80 25v46M48 71h64" className="fill-none stroke-mist-blue" strokeWidth="2.5" /> },
    { depth: 12, art: <rect x="74.5" y="39" width="11" height="24" rx="5.5" className="fill-lagoon" /> },
  ],
  // USB-C Hub
  'SKU-3': [
    {
      depth: -4,
      art: (
        <>
          <path d="M46 82H33c-8 0-13-5-13-13V52" className="fill-none stroke-rust" strokeWidth="7" strokeLinecap="round" />
          <rect x="12" y="34" width="16" height="22" rx="4" className="fill-rust" />
          <rect x="15.5" y="25" width="9" height="10" rx="2" className="fill-edge" />
        </>
      ),
    },
    { depth: 0, thick: true, art: <rect x="42" y="58" width="106" height="48" rx="11" className="fill-deep-teal" /> },
    {
      depth: 7,
      art: (
        <g className="fill-white">
          {[53, 75, 97].map((x) => (
            <rect key={x} x={x} y="75" width="15" height="14" rx="2.5" />
          ))}
          <rect x="119" y="78" width="18" height="8" rx="4" />
        </g>
      ),
    },
  ],
  // 4K Monitor 27-inch
  'SKU-4': [
    {
      depth: -10,
      art: (
        <g className="fill-abyss">
          <path d="M71 106h18l3 24H68z" />
          <ellipse cx="80" cy="132" rx="33" ry="6" />
        </g>
      ),
    },
    { depth: 0, thick: true, art: <rect x="8" y="24" width="144" height="88" rx="8" className="fill-abyss" /> },
    {
      depth: 5,
      art: (
        <>
          <rect x="14" y="30" width="132" height="74" rx="3" className="fill-mist-blue" />
          <circle cx="112" cy="52" r="9" className="fill-white" />
          <path d="M14 92c22-20 40-24 58-12 20 13 44 6 74-14v35a3 3 0 0 1-3 3H17a3 3 0 0 1-3-3z" className="fill-lagoon" />
        </>
      ),
    },
  ],
  // Noise-Cancelling Headphones
  'SKU-5': [
    { depth: 0, thick: true, art: <path d="M35 98V80a45 45 0 0 1 90 0v18" className="fill-none stroke-abyss" strokeWidth="11" strokeLinecap="round" /> },
    {
      depth: 3,
      art: (
        <g className="fill-abyss">
          <rect x="40" y="86" width="15" height="42" rx="7.5" />
          <rect x="105" y="86" width="15" height="42" rx="7.5" />
        </g>
      ),
    },
    {
      depth: 10,
      art: (
        <g className="fill-rust">
          <rect x="21" y="80" width="27" height="54" rx="12" />
          <rect x="112" y="80" width="27" height="54" rx="12" />
        </g>
      ),
    },
  ],
  // HD Webcam
  'SKU-6': [
    {
      depth: -6,
      art: (
        <>
          <rect x="70" y="98" width="20" height="18" className="fill-deep-teal" />
          <rect x="46" y="112" width="68" height="17" rx="7" className="fill-deep-teal" />
        </>
      ),
    },
    { depth: 0, thick: true, art: <circle cx="80" cy="64" r="41" className="fill-abyss" /> },
    { depth: 8, art: <circle cx="80" cy="64" r="27" className="fill-deep-teal" /> },
    {
      depth: 14,
      art: (
        <>
          <circle cx="80" cy="64" r="15" className="fill-abyss" />
          <circle cx="74" cy="58" r="4.5" className="fill-mist-blue" />
        </>
      ),
    },
  ],
  // Laptop Stand
  'SKU-7': [
    { depth: -8, art: <path d="M44 131 74 91M118 131 97 82" className="fill-none stroke-rust" strokeWidth="8" strokeLinecap="round" /> },
    { depth: 0, thick: true, art: <path d="M27 110 127 73M33 132h98" className="fill-none stroke-rust" strokeWidth="8" strokeLinecap="round" /> },
    { depth: 8, art: <path d="M27 98.5 124 62.5 142 22" className="fill-none stroke-abyss" strokeWidth="8" strokeLinecap="round" strokeLinejoin="round" /> },
  ],
  // Portable SSD 1 TB
  'SKU-8': [
    { depth: 0, thick: true, art: <path d="M57 24h36l20 20v80a12 12 0 0 1-12 12H57a12 12 0 0 1-12-12V36a12 12 0 0 1 12-12z" className="fill-deep-teal" /> },
    {
      depth: 5,
      art: (
        <>
          <path d="M60 66h38M60 78h38M60 90h38M60 102h38" className="fill-none stroke-abyss" strokeWidth="5" strokeLinecap="round" />
          <rect x="69" y="122" width="20" height="7" rx="3.5" className="fill-mist-blue" />
        </>
      ),
    },
    { depth: 9, art: <circle cx="60" cy="41" r="5" className="fill-rust" /> },
  ],
  // Ergonomic Office Chair
  'SKU-9': [
    {
      depth: -10,
      art: (
        <g className="fill-none stroke-abyss" strokeWidth="6" strokeLinecap="round">
          <path d="M80 98v28" />
          <path d="M80 122 46 135M80 122 61 142M80 122v22M80 122l19 20M80 122l34 13" strokeWidth="5" />
        </g>
      ),
    },
    { depth: 0, thick: true, art: <rect x="52" y="14" width="56" height="58" rx="17" className="fill-abyss" /> },
    { depth: 4, art: <path d="M80 74v14M43 62v18c0 5 3 8 8 8M117 62v18c0 5-3 8-8 8" className="fill-none stroke-deep-teal" strokeWidth="6" strokeLinecap="round" /> },
    { depth: 14, art: <ellipse cx="80" cy="92" rx="39" ry="11" className="fill-deep-teal" /> },
  ],
  // Limited Edition Desk Mat
  'SKU-10': [
    { depth: 0, thick: true, art: <rect x="7" y="47" width="146" height="66" rx="9" className="fill-abyss" /> },
    { depth: 3, art: <rect x="13.5" y="53.5" width="133" height="53" rx="5" className="fill-none stroke-mist-blue" strokeWidth="2" strokeDasharray="6 4.5" /> },
    { depth: 8, art: <path d="M128 96h16v28l-8-6-8 6z" className="fill-rust" /> },
  ],
}

// Something new in the backend's list that nobody has drawn yet: a parcel
export const UNKNOWN: Layer[] = [
  { depth: 0, thick: true, art: <rect x="32" y="44" width="96" height="82" rx="8" className="fill-deep-teal" /> },
  { depth: 6, art: <path d="M32 66h96M80 44v22" className="fill-none stroke-mist-blue" strokeWidth="5" /> },
]
