import { Alert, Button, Empty, Spin } from 'antd'
import { Status } from '../../components/Status'
import type { JobStatus } from '../library/knowledge-base/documentApi'

const labels: Record<JobStatus, string> = {
  pending: '等待执行', running: '正在执行', succeeded: '已完成', failed: '执行失败', cancelled: '已取消',
}

export function JobBadge({ status, label }: { status: JobStatus; label?: string }) {
  const tone = {
    pending: 'waiting', running: 'processing', succeeded: 'ready', failed: 'failed', cancelled: 'waiting',
  } as const
  return <Status type={tone[status]}>{label ?? labels[status]}</Status>
}

export function ListFeedback({ loading, error, empty, retry }: {
  loading?: boolean; error?: string; empty?: string; retry?: () => void
}) {
  if (error) return <Alert type="error" showIcon title={error}
    action={retry && <Button size="small" onClick={retry}>重试</Button>} />
  if (loading) return <div className="p2-feedback" role="status"><Spin size="small" /> 正在加载</div>
  if (empty) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={empty} />
  return null
}

export function formatCollectionDate(value: string) {
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
}
