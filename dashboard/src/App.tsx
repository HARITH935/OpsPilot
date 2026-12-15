import { AccessPanel } from './components/AccessPanel'
import { Banners } from './components/Banners'
import { Header } from './components/Header'
import { useCurrentPage } from './lib/router'
import { useViewer } from './lib/useViewer'
import { recordedSource } from './lib/healthSource'
import { Overview } from './pages/Overview'
import { Placeholder } from './pages/Placeholder'

// The recorded snapshot until step 12.2 brings the GraphQL API (BASE_URL keeps it working under /OpsPilot/ on Pages)
const health = recordedSource(`${import.meta.env.BASE_URL}recorded/health.json`)

export function App() {
  const page = useCurrentPage()
  const { viewer, logOut } = useViewer()

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <Banners />
      <Header page={page} viewer={viewer} onLogout={() => void logOut()} />
      <main className="mx-auto max-w-6xl px-6 py-8">
        {page === 'overview' ? <Overview source={health} /> : <Placeholder id={page} />}
        {page === 'overview' && <AccessPanel viewer={viewer} />}
      </main>
    </div>
  )
}
