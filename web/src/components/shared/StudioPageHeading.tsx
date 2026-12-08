import type { ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import './studio-page.css'

type Props = {
  icon: LucideIcon
  title: string
  description: string
  id?: string
  className?: string
  children?: ReactNode
}

export default function StudioPageHeading({ icon: Icon, title, description, id, className, children }: Props) {
  return <header className={['studio-page-heading', className].filter(Boolean).join(' ')}>
    <div className="studio-heading-main">
      <span className="studio-heading-icon" aria-hidden="true"><Icon size={25} strokeWidth={1.7} /></span>
      <div className="studio-heading-copy">
        <h1 id={id}>{title}</h1>
        <p>{description}</p>
      </div>
    </div>
    {children && <div className="studio-heading-actions">{children}</div>}
  </header>
}
