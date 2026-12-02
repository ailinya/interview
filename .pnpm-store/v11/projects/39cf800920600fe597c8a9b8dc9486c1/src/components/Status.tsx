import { Badge } from 'antd'
import type { ReactNode } from 'react'

const badgeStatus = {
  ready: 'success',
  processing: 'processing',
  waiting: 'warning',
  failed: 'error',
} as const

export function Status({ type, children }: {
  type: keyof typeof badgeStatus
  children: ReactNode
}) {
  return <Badge className="status" status={badgeStatus[type]} text={children} />
}
