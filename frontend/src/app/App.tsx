import { Component, lazy, Suspense, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, NavLink, Route, Routes, matchPath, useLocation } from 'react-router-dom'
import { ChevronRight, Menu, PanelLeft, X, ArrowLeft, Monitor, Clock3 } from 'lucide-react'
import { groups, pages } from './navigation'
import { Button, Card } from '../components/ui'
import { Overview } from '../features/overview/Overview'
import { ThemeSwitch } from './ThemeSwitch'
import { SessionProvider } from './session'

function Sidebar({ close }: { close?: () => void }) {
  return (
    <div className="nav-content">
      <div className="brand">
        <img width="32" height="32" src="/relay.svg" alt="" />
        <span>CacheRelay</span>
        {close && (
          <Button className="icon-button ml-auto" onClick={close} aria-label="Close navigation">
            <X />
          </Button>
        )}
      </div>
      <nav aria-label="Main">
        {groups.map(({ label, pages }) => (
          <div className="nav-group" key={label}>
            <p className="eyebrow">{label}</p>
            {pages.map(({ title, icon: Icon, path }) => (
              <NavLink key={path} to={path} end title={title} aria-label={title} onClick={close}>
                <Icon size={18} aria-hidden="true" />
                <span>{title}</span>
              </NavLink>
            ))}
          </div>
        ))}
      </nav>
    </div>
  )
}

function NotFound() {
  return (
    <>
      <h1>Page not found</h1>
      <Card className="mt-7 flex flex-col items-center gap-4 px-5 py-16 text-center">
        <Clock3 size={36} className="text-accent" aria-hidden="true" />
        <p>This address does not match a console page.</p>
        <Link className="button mt-2" to="/">
          <ArrowLeft size={16} />
          Back to overview
        </Link>
      </Card>
    </>
  )
}

const activeRoutes = {
  '/playground': lazy(() =>
    import('../features/playground/Playground').then((m) => ({ default: m.Playground })),
  ),
  '/inspector': lazy(() =>
    import('../features/inspector/Inspector').then((m) => ({ default: m.Inspector })),
  ),
  '/architecture': lazy(() =>
    import('../features/architecture/Architecture').then((m) => ({ default: m.Architecture })),
  ),
  '/docs': lazy(() =>
    import('../features/playground/ApiDocs').then((m) => ({ default: m.ApiDocs })),
  ),
  '/cache': lazy(() =>
    import('../features/analytics/Analytics').then((m) => ({ default: m.CacheAnalytics })),
  ),
  '/providers': lazy(() =>
    import('../features/analytics/Analytics').then((m) => ({ default: m.ProviderHealth })),
  ),
  '/usage': lazy(() =>
    import('../features/analytics/Analytics').then((m) => ({ default: m.UsageCost })),
  ),
  '/benchmarks': lazy(() =>
    import('../features/benchmarks/BenchmarkExplorer').then((m) => ({
      default: m.BenchmarkExplorer,
    })),
  ),
  '/demo': lazy(() => import('../features/demo/DemoLab').then((m) => ({ default: m.DemoLab }))),
}

class RouteBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <Card className="console-panel">
        <h1>Page unavailable</h1>
        <p role="alert">Check your connection and reload. Reloading clears the console session.</p>
        <Button className="self-start" onClick={() => window.location.reload()}>
          Reload page
        </Button>
      </Card>
    )
  }
}

export function App() {
  return (
    <SessionProvider>
      <ConsoleShell />
    </SessionProvider>
  )
}

function ConsoleShell() {
  const { pathname, search } = useLocation()
  const destination = pathname + (pathname === '/' ? search : '')
  const current = pages.find((page) => matchPath(page.path, pathname))
  const title = current?.title ?? 'Page not found'
  const dialog = useRef<HTMLDialogElement>(null)
  const main = useRef<HTMLElement>(null)
  const previousPath = useRef(destination)
  const [collapsed, setCollapsed] = useState(false)
  const toggleLabel = collapsed ? 'Expand sidebar' : 'Collapse sidebar'
  const close = () => dialog.current?.close()

  useEffect(() => {
    document.title = title + ' · CacheRelay'
    if (dialog.current?.open) dialog.current.close()
    if (previousPath.current !== destination) {
      previousPath.current = destination
      main.current?.focus({ preventScroll: true })
      window.scrollTo(0, 0)
    }
  }, [destination, title])

  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 1024px)')
    desktop.addEventListener('change', close)
    return () => desktop.removeEventListener('change', close)
  }, [])

  return (
    <div className={collapsed ? 'shell collapsed' : 'shell'}>
      <a className="skip" href="#content">
        Skip to content
      </a>
      <aside className="desktop-nav">
        <Sidebar />
      </aside>
      <dialog
        ref={dialog}
        id="mobile-navigation"
        aria-label="Navigation"
        onClick={(e) => {
          if (e.target === e.currentTarget) close()
        }}
      >
        <Sidebar close={close} />
      </dialog>
      <header className="topbar">
        <Button
          className="icon-button desktop-toggle"
          onClick={() => setCollapsed(!collapsed)}
          aria-expanded={!collapsed}
          aria-label={toggleLabel}
          title={toggleLabel}
        >
          <PanelLeft />
        </Button>
        <Button
          className="icon-button mobile-toggle"
          aria-label="Open navigation"
          aria-haspopup="dialog"
          aria-controls="mobile-navigation"
          onClick={() => dialog.current?.showModal()}
        >
          <Menu />
        </Button>
        <div className="crumb">
          <span className="hidden lg:inline">Console</span>
          <span className="flex items-center gap-2 text-base font-semibold lg:hidden">
            <img src="/relay.svg" width="22" height="22" alt="" />
            CacheRelay
          </span>
          <ChevronRight size={15} />
          <strong>{title}</strong>
        </div>
        <div className="ml-auto flex items-center gap-3">
          {import.meta.env.DEV && (
            <span className="environment">
              <Monitor size={15} />
              Local
            </span>
          )}
          <ThemeSwitch />
        </div>
      </header>
      <main id="content" ref={main} tabIndex={-1} aria-label={title}>
        <RouteBoundary key={pathname}>
          <Suspense
            fallback={
              <p className="card console-panel" role="status">
                Loading {title.toLowerCase()}…
              </p>
            }
          >
            <Routes>
              <Route path="/" element={<Overview />} />
              {Object.entries(activeRoutes).map(([path, View]) => (
                <Route key={path} path={path} element={<View />} />
              ))}
              <Route path="*" element={<NotFound />} />
            </Routes>
          </Suspense>
        </RouteBoundary>
      </main>
    </div>
  )
}
