import { Button, Select, Tag } from 'antd'
import { useCallback, useState } from 'react'
import { formatCollectionDate, ListFeedback } from '../../collection/CollectionFeedback'
import { usePagedList } from '../../collection/collectionHooks'
import { interviewStatusLabels, type InterviewApi, type InterviewStatus } from '../interviewApi'
import '../question-generation/personal-questions.css'
import './personal-records.css'

function InterviewRecords({ api, onOpen }: {
  api: InterviewApi
  onOpen: (id: string, report?: boolean) => void
}) {
  const [status, setStatus] = useState<InterviewStatus>()
  const load = useCallback((cursor: string | null, signal: AbortSignal) => api.list(status, cursor, signal), [api, status])
  const list = usePagedList(load)

  return <section className="form-card personal-record-panel" aria-labelledby="personal-interview-records-title">
    <h2 id="personal-interview-records-title">面试记录</h2>
    <div className="personal-question-actions">
      <Select aria-label="筛选面试状态" value={status} onChange={setStatus} allowClear placeholder="全部状态"
        options={Object.entries(interviewStatusLabels).map(([value, label]) => ({ value, label }))} />
      <Button onClick={list.reload}>刷新记录</Button>
    </div>
    <ListFeedback loading={list.loading && !list.items.length} error={list.error}
      retry={list.cursor ? list.more : list.reload} empty={!list.items.length ? '暂无匹配的面试记录' : undefined} />
    <ul className="personal-question-list">
      {list.items.map((item) => <li key={item.id}>
        <div className="personal-question-actions">
          <h3>{item.title}</h3><Tag>{interviewStatusLabels[item.status]}</Tag>
        </div>
        <p>已作答 {item.answeredCount} / {item.questionCount} 题 · {formatCollectionDate(item.updatedAt)}</p>
        <div className="personal-question-actions">
          <Button type="primary" onClick={() => onOpen(item.id, item.status === 'completed' ||
            item.status === 'evaluating' || item.status === 'evaluation_failed')}>
            {item.status === 'completed' ? '查看报告' : item.status === 'in_progress' ? '继续面试'
              : item.status === 'awaiting_transcripts' ? '查看转写' : '查看评审'}
          </Button>
        </div>
      </li>)}
    </ul>
    {list.cursor && <Button loading={list.loading} onClick={() => void list.more()}>加载更多</Button>}
  </section>
}

export default function InterviewReportsPage({ interviews, onOpen }: {
  interviews: InterviewApi
  onOpen: (id: string, report?: boolean) => void
}) {
  return <main className="generic-page personal-questions" data-testid="personal-interview-reports">
    <header className="page-heading"><h1>报告</h1></header>
    <InterviewRecords api={interviews} onOpen={onOpen} />
  </main>
}
