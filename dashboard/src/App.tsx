import { AccessPanel } from './components/AccessPanel'
import { Banners } from './components/Banners'
import { Header } from './components/Header'
import { useCurrentPage } from './lib/router'
import { useViewer } from './lib/useViewer'
import { REPLAY_MODE } from './config'
import { graphqlSource, recordedSource, withFallback } from './lib/healthSource'
import { Architecture } from './pages/Architecture'
import { Overview } from './pages/Overview'
import { Placeholder } from './pages/Placeholder'

// BASE_URL keeps the recording working under /OpsPilot/ on Pages. The Pages build has no gateway behind it (ADR 0016):
// only the recording. Every other build asks the gateway's /graphql (12.2c) and falls back to the recording, labelled.
const recording = recordedSource(`${import.meta.env.BASE_URL}recorded/health.json`)
const health = REPLAY_MODE ? recording : withFallback(graphqlSource('/graphql'), recording)

export function App() {
  const page = useCurrentPage()
  const { viewer, logOut } = useViewer()

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <Banners />
      <Header page={page} viewer={viewer} onLogout={() => void logOut()} />
      <main className="mx-auto max-w-6xl px-6 py-8">
        {page === 'overview' ? (
          <Overview source={health} />
        ) : page === 'architecture' ? (
          <Architecture />
        ) : (
          <Placeholder id={page} />
        )}
        {page === 'overview' && <AccessPanel viewer={viewer} />}
      </main>
    </div>
  )
}
