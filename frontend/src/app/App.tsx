import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Route, Routes, matchPath, useLocation } from 'react-router-dom'
import { ChevronRight, Menu, PanelLeft, X, ArrowLeft, Monitor, Clock3 } from 'lucide-react'
import { groups, pages, type Page } from './navigation'
import { Button, Card, Planned } from '../components/ui'
import { Overview } from '../features/overview/Overview'
import { ThemeSwitch } from './ThemeSwitch'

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
            <h2 className="eyebrow">{label}</h2>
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

function Placeholder({ page }: { page?: Page }) {
  const Icon = page?.icon ?? Clock3
  return (
    <>
      <h1>{page?.title ?? 'Page not found'}</h1>
      <Card className="mt-7 flex flex-col items-center gap-4 px-5 py-16 text-center">
        <Icon size={36} className="text-accent" aria-hidden="true" />
        {page && 'phase' in page ? (
          <>
            <Planned>{page.phase}</Planned>
            <h2>This tool is not available yet</h2>
            <p>{page.description}</p>
          </>
        ) : (
          <p>This address does not match a console page.</p>
        )}
        <Link className="button mt-2" to="/">
          <ArrowLeft size={16} />
          Back to overview
        </Link>
      </Card>
    </>
  )
}

export function App() {
  const { pathname } = useLocation()
  const current = pages.find((page) => matchPath(page.path, pathname))
  const title = current?.title ?? 'Page not found'
  const dialog = useRef<HTMLDialogElement>(null)
  const main = useRef<HTMLElement>(null)
  const [collapsed, setCollapsed] = useState(false)
  const toggleLabel = collapsed ? 'Expand sidebar' : 'Collapse sidebar'
  const close = () => dialog.current?.close()

  useEffect(() => {
    document.title = title + ' · CacheRelay'
    if (dialog.current?.open) dialog.current.close()
    main.current?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
  }, [pathname, title])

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
      <main id="content" ref={main} tabIndex={-1}>
        <Routes>
          <Route path="/" element={<Overview />} />
          {pages
            .filter((page) => page.path !== '/')
            .map((page) => (
              <Route key={page.path} path={page.path} element={<Placeholder page={page} />} />
            ))}
          <Route path="*" element={<Placeholder />} />
        </Routes>
      </main>
    </div>
  )
}
