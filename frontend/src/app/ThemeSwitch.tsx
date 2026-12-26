import { useState } from 'react'
import { Moon, Sun } from 'lucide-react'
import { Button } from '../components/ui'

export function ThemeSwitch() {
  const [light, setLight] = useState(() => document.documentElement.dataset.theme === 'light')
  const label = light ? 'Switch to dark theme' : 'Switch to light theme'
  function toggle() {
    const theme = light ? 'dark' : 'light'
    document.documentElement.dataset.theme = theme
    setLight(!light)
    try {
      localStorage.setItem('cacherelay.theme', theme)
    } catch {
      // Keep the in-memory choice when storage is disabled.
    }
  }
  return (
    <Button className="icon-button" aria-label={label} title={label} onClick={toggle}>
      {light ? <Moon /> : <Sun />}
    </Button>
  )
}
