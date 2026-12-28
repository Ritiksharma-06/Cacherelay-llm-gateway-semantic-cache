try {
  if (globalThis.localStorage.getItem('cacherelay.theme') === 'light')
    globalThis.document.documentElement.dataset.theme = 'light'
} catch {
  // Retain the default theme when storage is unavailable.
}
