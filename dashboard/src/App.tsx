import { useMemo } from 'react'
import type { Viewer } from './types/auth'
import { AccessPanel } from './components/AccessPanel'
import { Banners } from './components/Banners'
import { Header } from './components/Header'
import { useCurrentIncidentId, useCurrentPage } from './lib/router'
import { useViewer } from './lib/useViewer'
import { REPLAY_MODE, WITH_SHOP } from './config'
import { graphqlSource, recordedSource, withFallback } from './lib/healthSource'
import { graphqlIncident, incidentWithFallback, recordedIncident } from './lib/incidentDetail'
import { graphqlIncidents, incidentsWithFallback, recordedIncidents } from './lib/incidents'
import { recordedEvals } from './lib/evals'
import { useTellTheShop } from './lib/replay'
import { useConfirmSeen } from './lib/shopNews'
import { recordedStory } from './lib/story'
import { labSource, noLab } from './lib/live'
import { recordedScenarios } from './lib/scenarios'
import { Architecture } from './pages/Architecture'
import { ChaosLab } from './pages/ChaosLab'
import { IncidentDetail } from './pages/IncidentDetail'
import { Evals } from './pages/Evals'
import { Incidents } from './pages/Incidents'
import { Overview } from './pages/Overview'
import { Replay } from './pages/Replay'

// BASE_URL keeps the recording working under /OpsPilot/ on Pages. The Pages build has no gateway behind it (ADR 0016):
// only the recording. Every other build asks the gateway's /graphql (12.2c) and falls back to the recording, labelled.
const recording = recordedSource(`${import.meta.env.BASE_URL}recorded/health.json`)
const health = REPLAY_MODE ? recording : withFallback(graphqlSource('/graphql'), recording)

const recordedList = recordedIncidents(`${import.meta.env.BASE_URL}recorded/incidents.json`)
const incidents = REPLAY_MODE ? recordedList : incidentsWithFallback(graphqlIncidents('/graphql'), recordedList)

const recordedFile = `${import.meta.env.BASE_URL}recorded/incidents.json`
const scenarios = recordedScenarios(`${import.meta.env.BASE_URL}recorded/scenarios.json`)
const lab = REPLAY_MODE ? noLab : labSource() // what "Break it yourself" can do right now (12.7)
// The replay page exists only beside the shop. Asked here, at build time, so that every other build leaves its code out
const story = WITH_SHOP ? recordedStory(recordedFile) : null
const evals = recordedEvals(`${import.meta.env.BASE_URL}recorded/evals.json`)

// One source per incident id (a new one when the URL's id changes, so the loop starts over)
function IncidentRoute({ id, viewer }: { id: string; viewer: Viewer }) {
  const source = useMemo(() => {
    const recorded = recordedIncident(recordedFile, id)
    return REPLAY_MODE ? recorded : incidentWithFallback(graphqlIncident('/graphql', id), recorded)
  }, [id])
  // The key: another incident gets a page of its own, without the last one's plan or "Approved" still on it
  return <IncidentDetail key={id} source={source} viewer={viewer} health={health} />
}

// The shop's trouble follows the replay, and the shop's news is read, whichever page is open. Draws nothing
function BesideTheShop() {
  useTellTheShop()
  useConfirmSeen()
  return null
}

export function App() {
  const page = useCurrentPage()
  const incidentId = useCurrentIncidentId()
  const { viewer, logOut } = useViewer()

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {WITH_SHOP && <BesideTheShop />}
      <Banners />
      <Header page={page} viewer={viewer} onLogout={() => void logOut()} />
      {/* break-words: evidence holds long ids and addresses without a space, wider than a phone */}
      <main className="mx-auto max-w-6xl px-6 py-8 break-words">
        {story && page === 'replay' ? (
          <Replay source={story} />
        ) : page === 'overview' ? (
          <Overview source={health} />
        ) : page === 'incidents' ? (
          incidentId ? <IncidentRoute id={incidentId} viewer={viewer} /> : <Incidents source={incidents} />
        ) : page === 'chaos-lab' ? (
          <ChaosLab source={scenarios} viewer={viewer} replayMode={REPLAY_MODE} lab={lab} incidentsFile={recordedFile} />
        ) : page === 'evals' ? (
          <Evals source={evals} />
        ) : (
          <Architecture />
        )}
        {/* Not on the public page: nobody can log in there, so it has no access to explain */}
        {page === 'overview' && !REPLAY_MODE && <AccessPanel viewer={viewer} />}
      </main>
    </div>
  )
}
