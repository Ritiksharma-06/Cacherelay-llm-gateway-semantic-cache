import type { ComponentProps, ReactNode } from 'react'

export function Button({ className = '', ...props }: ComponentProps<'button'>) {
  return <button type="button" className={'button ' + className} {...props} />
}

export function Card({ className = '', ...props }: ComponentProps<'section'>) {
  return <section className={'card ' + className} {...props} />
}

export function Planned({ children }: { children: ReactNode }) {
  return <span className="planned">Planned · {children}</span>
}
