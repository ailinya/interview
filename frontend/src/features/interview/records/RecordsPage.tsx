import { Button, Card, Segmented } from 'antd'
import { useState } from 'react'
import { Icon } from '../../../components/Icon'
import { Status } from '../../../components/Status'

export default function RecordsPage({ onStart }: { onStart: () => void }) {
  const [tab, setTab] = useState('题单')
  return (
    <div className="generic-page">
      <div className="page-heading with-tabs">
        <div>
          <span className="eyebrow">模拟面试</span>
          <h1>整理</h1>
        </div>
        <Segmented
          aria-label="记录分类"
          options={['题单', '面试记录']}
          value={tab}
          onChange={setTab}
        />
      </div>
      <div className="records-grid">
        {(tab === '题单'
          ? [
              ['RAG 系统设计专项面试', 'AI 学习资料', '5 道主问题', '2 天前'],
              [
                'LangGraph 工作流进阶',
                'LangGraph 入门视频.mp4',
                '6 道主问题',
                '11月23日',
              ],
              ['后端系统设计基础', '后端工程', '8 道主问题', '11月20日'],
            ]
          : [
              [
                'RAG 系统设计专项面试',
                '已完成 · 报告可查看',
                '回答 5 / 5',
                '今天 10:35',
              ],
              ['LangGraph 工作流进阶', '进行中', '回答 3 / 6', '昨天 16:20'],
              [
                '后端系统设计基础',
                '已完成 · 报告可查看',
                '回答 7 / 8',
                '11月21日',
              ],
            ]
        ).map((r, i) => (
          <Card className="record-card" key={r[0]} styles={{ body: { padding: 0 } }}>
            <div className="record-head">
              <span className={i === 1 ? 'amber' : ''}>
                <Icon
                  name={
                    tab === '题单' ? 'bookmark' : i === 1 ? 'clock' : 'check'
                  }
                  size={19}
                />
              </span>
              <Status type={i === 1 ? 'waiting' : 'ready'}>
                {tab === '题单' ? '已保存' : r[1].split(' · ')[0]}
              </Status>
            </div>
            <h3>{r[0]}</h3>
            <p>{r[1]}</p>
            <div className="record-meta">
              <span>{r[2]}</span>
              <span>{r[3]}</span>
            </div>
            <div className="record-actions">
              <Button>
                {tab === '题单'
                  ? '查看题目'
                  : i === 1
                    ? '继续面试'
                    : '查看报告'}
              </Button>
              <Button
                type="primary"
                onClick={tab === '题单' || i === 1 ? onStart : undefined}
              >
                {tab === '题单' ? '开始面试' : '打开'}
              </Button>
            </div>
          </Card>
        ))}
      </div>
    </div>
  )
}
