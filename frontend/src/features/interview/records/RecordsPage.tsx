import { Button, Card, Modal } from 'antd'
import { useState } from 'react'
import { Icon } from '../../../components/Icon'
import { Status } from '../../../components/Status'

export default function RecordsPage({ onStart }: { onStart: () => void }) {
  const [report, setReport] = useState<string>()
  const records = [
    { title: 'RAG 系统设计专项面试', state: '已完成', progress: '回答 5 / 5', date: '今天 10:35', score: 86 },
    { title: 'LangGraph 工作流进阶', state: '进行中', progress: '回答 3 / 6', date: '昨天 16:20', score: null },
    { title: '后端系统设计基础', state: '已完成', progress: '回答 7 / 8', date: '11月21日', score: 79 },
  ]
  const selected = records.find(({ title }) => title === report)
  return (
    <div className="generic-page">
      <header className="page-heading"><h1>报告</h1></header>
      <div className="records-grid">
        {records.map(({ title, state, progress, date, score }) => (
          <Card className="record-card" key={title} styles={{ body: { padding: 0 } }}>
            <div className="record-head">
              <span className={score === null ? 'amber' : ''}>
                <Icon name={score === null ? 'clock' : 'check'} size={19} />
              </span>
              <Status type={score === null ? 'waiting' : 'ready'}>{state}</Status>
            </div>
            <h3>{title}</h3>
            <div className="record-meta">
              <span>{progress}</span>
              <span>{date}</span>
            </div>
            <div className="record-actions">
              <Button type="primary" onClick={score === null ? onStart : () => setReport(title)}>
                {score === null ? '继续面试' : '查看报告'}
              </Button>
            </div>
          </Card>
        ))}
      </div>
      {selected && <Modal open title="示例面试报告" onCancel={() => setReport(undefined)}
        footer={<Button onClick={() => setReport(undefined)}>关闭</Button>}>
        <h2>{selected.title}</h2>
        <p>综合评分 {selected.score} / 100</p>
        <p>可以补充实际项目示例，说明判断依据和处理过程。</p>
      </Modal>}
    </div>
  )
}
