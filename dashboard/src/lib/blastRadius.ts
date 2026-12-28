import type { CallLink } from '../types/health'
import { layout, mergeLinks, type MergedLink, type Placed } from './health'

// The blast radius of an incident, drawn on the shop's own map (Part B section B11): the service that alarmed first, the
// others in reach (they alarmed too, or depend on one that did: agent/app/dependencies.py), and the rest.
export type BlastRole = 'alarmed' | 'affected' | 'spared'

export interface BlastMap {
  boxes: (Placed & { role: BlastRole })[]
  arrows: (MergedLink & { inside: boolean })[] // inside: between two services of the blast radius
}

// `known`: the services of the map. One the agent named and the map lacks (no traffic lately) is still drawn.
export function blastMap(service: string, radius: string[], known: string[], links: CallLink[]): BlastMap {
  const affected = new Set(radius)
  const roleOf = (name: string): BlastRole => (name === service ? 'alarmed' : affected.has(name) ? 'affected' : 'spared')
  const placed = layout([...new Set([...known, service, ...radius])], links, 'api-gateway')
  return {
    boxes: placed.map((p) => ({ ...p, role: roleOf(p.name) })),
    arrows: mergeLinks(links, placed).map((l) => ({ ...l, inside: roleOf(l.from) !== 'spared' && roleOf(l.to) !== 'spared' })),
  }
}

// The picture in one sentence, for a screen reader
export function blastWords(service: string, radius: string[]): string {
  const others = radius.filter((name) => name !== service)
  return others.length === 0
    ? `Blast radius of ${service}, which alarmed: no other service can be hit.`
    : `Blast radius of ${service}, which alarmed first: ${others.join(', ')} can be hit too.`
}
