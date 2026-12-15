import { AccessPanel } from './components/AccessPanel'
import { Banners } from './components/Banners'
import { Header } from './components/Header'
import { useCurrentPage } from './lib/router'
import { useViewer } from './lib/useViewer'
import { Placeholder } from './pages/Placeholder'

export function App() {
  const page = useCurrentPage()
  const { viewer, logOut } = useViewer()

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <Banners />
      <Header page={page} viewer={viewer} onLogout={() => void logOut()} />
      <main className="mx-auto max-w-6xl px-6 py-8">
        <Placeholder id={page} />
        {page === 'overview' && <AccessPanel viewer={viewer} />}
      </main>
    </div>
  )
}
