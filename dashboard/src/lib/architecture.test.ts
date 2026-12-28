import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import {
  FLOWS,
  PARTS,
  PART_HEIGHT,
  PART_WIDTH,
  FRAMES,
  GROUPS,
  PLANES,
  connectionsOf,
  nameOf,
  partById,
  repoUrl,
  sidesFor,
  touches,
  type Part,
} from './architecture'

const REPO_ROOT = fileURLToPath(new URL('../../../', import.meta.url)) // dashboard/src/lib → the repository's top folder
const ids = new Set([...PARTS.map((p) => p.id), ...FRAMES.map((f) => f.id)])
const part = (id: string): Part => {
  const found = partById(id)
  if (!found) throw new Error(`no part ${id}`)
  return found
}

describe('the diagram is consistent', () => {
  it('has no two parts or planes with the same id', () => {
    const all = [...PARTS.map((p) => p.id), ...FRAMES.map((f) => f.id)]
    expect(new Set(all).size).toBe(all.length)
  })

  it('draws every arrow between things that exist', () => {
    for (const flow of FLOWS) {
      expect(ids.has(flow.from), `from ${flow.from}`).toBe(true)
      expect(ids.has(flow.to), `to ${flow.to}`).toBe(true)
    }
  })

  it('has no arrow twice', () => {
    const keys = FLOWS.map((f) => `${f.from}->${f.to}`)
    expect(new Set(keys).size).toBe(keys.length)
  })

  it('links every built part to code that exists in the repository (no dead link)', () => {
    for (const p of PARTS.filter((x) => x.status === 'built')) {
      expect(p.repo, `${p.id} has no repo path`).toBeDefined()
      expect(existsSync(`${REPO_ROOT}${p.repo ?? ''}`), `${p.repo ?? ''} does not exist`).toBe(true)
    }
  })

  it('never shows a planned part as built: a planned part names its phase and has no code link', () => {
    // none is planned today (the last three were built in phases 5, 10 and 11); the rule stays for the next one
    for (const p of PARTS.filter((x) => x.status === 'planned')) {
      expect(p.phase, `${p.id} names no phase`).toMatch(/^Phase \d+$/)
      expect(p.repo, `${p.id} links code that doesn't exist yet`).toBeUndefined()
    }
  })

  it('shows what phases 5, 10 and 11 built as built', () => {
    for (const id of ['argocd', 'executor', 'memory']) expect(part(id).status, id).toBe('built')
  })

  it('does not name a phase on a built part', () => {
    for (const p of PARTS.filter((x) => x.status === 'built')) expect(p.phase).toBeUndefined()
  })

  it('puts each part inside its plane, and the outside parts outside both', () => {
    for (const p of PARTS) {
      const plane = PLANES.find((box) => box.id === `${p.plane}-plane`)
      const inside = (box: (typeof PLANES)[number]) =>
        p.x >= box.x && p.y >= box.y && p.x + PART_WIDTH <= box.x + box.width && p.y + PART_HEIGHT <= box.y + box.height
      if (p.plane === 'outside') expect(PLANES.some(inside), `${p.id} sits in a plane`).toBe(false)
      else expect(plane && inside(plane), `${p.id} is outside the ${p.plane} plane`).toBe(true)
    }
  })

  it('keeps a grouped part inside its group frame, and the group frame inside its plane', () => {
    const group = GROUPS.find((g) => g.id === 'shop-services')
    expect(group).toBeDefined()
    const members = PARTS.filter((p) => p.frame === 'shop-services')
    expect(members.map((p) => p.id).sort()).toEqual(['inventory', 'order', 'payment'])
    for (const p of members) {
      expect(p.x >= (group?.x ?? 0) && p.x + PART_WIDTH <= (group?.x ?? 0) + (group?.width ?? 0), `${p.id} sideways`).toBe(true)
      expect(p.y >= (group?.y ?? 0) && p.y + PART_HEIGHT <= (group?.y ?? 0) + (group?.height ?? 0), `${p.id} up/down`).toBe(true)
    }
    const plane = PLANES.find((f) => f.id === 'data-plane')
    expect(group && plane && group.x >= plane.x && group.x + group.width <= plane.x + plane.width).toBe(true)
    expect(group && plane && group.y >= plane.y && group.y + group.height <= plane.y + plane.height).toBe(true)
  })

  it('has no two parts on top of each other', () => {
    for (const a of PARTS) {
      for (const b of PARTS) {
        if (a.id >= b.id) continue
        const apart = a.x + PART_WIDTH <= b.x || b.x + PART_WIDTH <= a.x || a.y + PART_HEIGHT <= b.y || b.y + PART_HEIGHT <= a.y
        expect(apart, `${a.id} overlaps ${b.id}`).toBe(true)
      }
    }
  })

  it('explains every part in a sentence or more', () => {
    for (const p of PARTS) expect(p.summary.length, p.id).toBeGreaterThan(40)
  })
})

describe('repoUrl', () => {
  it('points at a path on the main branch', () => {
    expect(repoUrl('agent/mcp_servers')).toBe('https://github.com/HARITH935/OpsPilot/tree/main/agent/mcp_servers')
  })
  it('points at the repository itself without a path', () => {
    expect(repoUrl()).toBe('https://github.com/HARITH935/OpsPilot')
  })
})

describe('sidesFor', () => {
  it('leaves to the right and arrives on the left for a target further right', () => {
    expect(sidesFor({ from: 'traefik', to: 'gateway' })).toEqual({ source: 'r', target: 'l' })
  })
  it('leaves to the left for a target further left', () => {
    expect(sidesFor({ from: 'gateway', to: 'traefik' })).toEqual({ source: 'l', target: 'r' })
  })
  it('goes down for a target below, up for one above (when the height gap is the longer one)', () => {
    expect(sidesFor({ from: 'agent', to: 'tools' })).toEqual({ source: 'b', target: 't' })
    expect(sidesFor({ from: 'tools', to: 'agent' })).toEqual({ source: 't', target: 'b' })
    expect(sidesFor({ from: 'dashboard', to: 'gateway' })).toEqual({ source: 't', target: 'b' })
  })
  it('goes round the named side when asked, at both ends', () => {
    expect(sidesFor({ from: 'kafka', to: 'agent', via: 'right' })).toEqual({ source: 'r', target: 'r' })
    expect(sidesFor({ from: 'kafka', to: 'agent', via: 'left' })).toEqual({ source: 'l', target: 'l' })
  })
  it('always uses top and bottom for an arrow to or from a whole plane, however far sideways the other end is', () => {
    expect(sidesFor({ from: 'chaos', to: 'data-plane' })).toEqual({ source: 't', target: 'b' })
    expect(sidesFor({ from: 'data-plane', to: 'telemetry' })).toEqual({ source: 'b', target: 't' })
  })
  it('uses the sides for an arrow to a group frame (it is no wider than a part)', () => {
    expect(sidesFor({ from: 'gateway', to: 'shop-services' })).toEqual({ source: 'r', target: 'l' })
  })
})

describe('touches and connectionsOf', () => {
  it('lights every arrow when nothing is selected', () => {
    expect(FLOWS.every((flow) => touches(null, flow))).toBe(true)
  })
  it('lights the arrows into and out of the selected part', () => {
    expect(touches('gateway', { from: 'traefik', to: 'gateway' })).toBe(true)
    expect(touches('gateway', { from: 'gateway', to: 'order' })).toBe(true)
    expect(touches('gateway', { from: 'order', to: 'kafka' })).toBe(false)
  })
  it('counts an arrow of the whole plane for a part in it, but not for a part outside', () => {
    expect(touches('order', { from: 'data-plane', to: 'telemetry' })).toBe(true)
    expect(touches('agent', { from: 'data-plane', to: 'telemetry' })).toBe(false)
    expect(touches('visitors', { from: 'data-plane', to: 'telemetry' })).toBe(false)
  })
  it('lists whom a part sends to and receives from', () => {
    const { to, from } = connectionsOf('gateway')
    // its own arrows, and the data plane's telemetry arrow (the gateway is in the data plane and sends telemetry too)
    expect(to.map((f) => f.to).sort()).toEqual(['agent', 'chaos', 'redis', 'shop-services', 'telemetry'])
    // chaos injects faults into the whole data plane, the gateway included
    expect(from.map((f) => f.from).sort()).toEqual(['chaos', 'dashboard', 'traefik'])
  })
  it('gives a data-plane part the telemetry arrow of its plane', () => {
    expect(connectionsOf('payment').to.some((f) => f.to === 'telemetry')).toBe(true)
  })
  it('gives a shop service the arrows of its group (Kafka, PostgreSQL) and of its plane, and the gateway’s routes', () => {
    const { to, from } = connectionsOf('payment')
    expect(to.map((f) => f.to).sort()).toEqual(['kafka', 'postgres', 'telemetry'])
    expect(from.map((f) => f.from).sort()).toEqual(['chaos', 'gateway'])
  })
  it('does not give a part of another group the group’s arrows', () => {
    expect(connectionsOf('gateway').to.some((f) => f.to === 'kafka')).toBe(false)
    expect(connectionsOf('redis').to.some((f) => f.to === 'kafka')).toBe(false)
  })
  it('connects the planned parts to the agent only as receivers', () => {
    expect(connectionsOf('executor').from.map((f) => f.from)).toEqual(['agent'])
    expect(connectionsOf('executor').to).toEqual([])
  })
})

describe('nameOf', () => {
  it('names parts and planes, and falls back to the id', () => {
    expect(nameOf('agent')).toBe('Agent (LangGraph)')
    expect(nameOf('data-plane')).toBe('Data plane')
    expect(nameOf('nope')).toBe('nope')
  })
  it('knows the order-service part by its service name', () => {
    expect(part('order').label).toBe('order-service')
  })
})
