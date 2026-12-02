import { Alert, Badge, Button, Empty, Popover, Progress, Spin } from 'antd'
import { useState } from 'react'
import { Icon } from '../../../components/Icon'
import { Status } from '../../../components/Status'
import type { DocumentJob } from './documentApi'
import { isActiveJob, type DocumentTasks } from './useDocumentTasks'

const stageLabel: Record<DocumentJob['stage'], string> = {
  queued: '等待处理', parse: '解析原文', chunk: '切分内容', embed: '生成向量',
  vector_index: '写入向量索引', text_index: '写入全文索引', publish: '发布索引',
}

export function DocumentTaskPopover({ tasks }: { tasks: DocumentTasks }) {
  const [open, setOpen] = useState(false)
  const content = (
    <div className="task-popover live-task-popover">
      <div className="popover-head">
        <b>上传任务</b>
        <Button type="link" size="small" onClick={() => setOpen(false)}>收起</Button>
      </div>
      {tasks.error && <Alert type="error" showIcon title={tasks.error}
        action={<Button size="small" onClick={tasks.refresh}>刷新</Button>} />}
      <div className="live-task-list" aria-label="上传与索引任务列表">
        {tasks.loading && <div role="status"><Spin size="small" /> 加载任务</div>}
        {!tasks.loading && !tasks.transfers.length && !tasks.jobs.length && !tasks.error &&
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无上传任务" />}
        {tasks.transfers.map((transfer) => (
          <div className="task-entry" key={transfer.key}>
            <div className="file-icon"><Icon name="upload" size={17} /></div>
            <div>
              <strong>{transfer.file.name}</strong>
              {transfer.status === 'uploading' ? (
                <>
                  <Status type="processing">{transfer.progress === 100 ? '等待服务端受理' : '正在上传'}</Status>
                  <Progress percent={transfer.progress} size="small" />
                </>
              ) : (
                <>
                  <Status type="failed">上传失败</Status>
                  <span>{transfer.error}</span>
                </>
              )}
            </div>
            {transfer.status === 'failed' && <div className="live-task-actions">
              <Button type="link" size="small" aria-label={`重传 ${transfer.file.name}`}
                onClick={() => void tasks.runTransfer(transfer)}>重传</Button>
              <Button type="link" size="small" aria-label={`移除失败记录 ${transfer.file.name}`}
                onClick={() => tasks.discardTransfer(transfer.key)}>移除</Button>
            </div>}
          </div>
        ))}
        {tasks.jobs.map((job) => (
          <div className="task-entry" key={job.id}>
            <div className="file-icon"><Icon name="file" size={17} /></div>
            <div>
              <strong>{tasks.names[job.documentId] ?? '索引任务'}</strong>
              {job.status === 'succeeded' && <Status type="ready">处理完成</Status>}
              {job.status === 'cancelled' && <Status type="waiting">已取消</Status>}
              {job.status === 'failed' && <>
                <Status type="failed">{stageLabel[job.stage]}失败</Status>
                {job.failure && <span>{job.failure.message}</span>}
              </>}
              {isActiveJob(job.status) && <>
                <Status type={job.status === 'pending' ? 'waiting' : 'processing'}>{stageLabel[job.stage]}</Status>
                {job.progressPercent !== null && <Progress percent={job.progressPercent} size="small" />}
              </>}
            </div>
            {job.status === 'failed' && job.failure?.retryable && <Button
              type="link" size="small" loading={tasks.retrying === job.id}
              aria-label={`重试索引 ${tasks.names[job.documentId] ?? ''}`.trim()}
              onClick={() => void tasks.retryJob(job.id)}>重试索引</Button>}
          </div>
        ))}
      </div>
      {tasks.nextCursor && <Button type="link" block onClick={() => void tasks.loadMore()}>加载更多任务</Button>}
    </div>
  )
  return (
    <Popover open={open} trigger="click" placement="bottomRight" content={content} onOpenChange={(next) => {
      setOpen(next)
      if (next) tasks.refresh()
    }}>
      <Button icon={<Icon name="task" size={17} />} aria-expanded={open}>
        上传任务 <Badge count={tasks.pending} size="small" />
      </Button>
    </Popover>
  )
}
