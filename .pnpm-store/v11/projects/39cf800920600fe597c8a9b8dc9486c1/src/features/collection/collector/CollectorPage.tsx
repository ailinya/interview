import { Button, Card, Input, Spin, Tag } from 'antd'
import { useState } from 'react'
import { Icon } from '../../../components/Icon'
import { Status } from '../../../components/Status'

export default function CollectorPage() {
  const [search, setSearch] = useState('')
  const [running, setRunning] = useState(false)
  return (
    <div className="generic-page">
      <div className="page-heading">
        <div>
          <span className="eyebrow">资料采集</span>
          <h1>采集</h1>
          <p>搜索公开网页，将优质内容采集为可整理的素材。</p>
        </div>
        <Button>
          <Icon name="clock" size={16} />
          最近任务
        </Button>
      </div>
      <div className="collector-search">
        <Input
          prefix={<Icon name="search" size={21} />}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="采集主题或关键词"
          placeholder="输入你想采集的主题或关键词"
        />
        <Button aria-label="语音输入" icon={<Icon name="mic" size={19} />} />
        <Button type="primary" onClick={() => setRunning(true)}>
          开始搜索
        </Button>
      </div>
      {running && (
        <div className="agent-process">
          <div className="section-title">
            <div>
              <Icon name="spark" size={17} />
              <b>采集过程</b>
              <Status type="processing">执行中</Status>
            </div>
            <span>已运行 6 秒</span>
          </div>
          <div className="process-line">
            <span className="process-check">
              <Icon name="check" size={13} />
            </span>
            <div>
              <b>web_search</b>
              <small>搜索「{search || 'RAG 最佳实践'}」</small>
            </div>
            <time>1.2s</time>
          </div>
          <div className="process-line">
            <Spin size="small" />
            <div>
              <b>extract_web_content</b>
              <small>正在分析 8 个搜索结果的正文质量</small>
            </div>
            <time>进行中</time>
          </div>
        </div>
      )}
      <div className="section-block">
        <div className="section-title">
          <div>
            <h2>已采集文章</h2>
            <Tag variant="filled">6</Tag>
          </div>
          <Input
            className="search-box small"
            prefix={<Icon name="search" size={15} />}
            aria-label="搜索文章"
            placeholder="搜索文章"
          />
        </div>
        <div className="article-grid">
          {[
            [
              '构建生产级 RAG 系统的十个关键实践',
              'LangChain Blog',
              '今天 14:32',
              '待整理',
            ],
            [
              '从向量检索到混合搜索：完整技术指南',
              'InfoQ',
              '今天 14:31',
              '待整理',
            ],
            [
              'Advanced RAG Techniques: An Illustrated Overview',
              'Towards AI',
              '昨天 19:08',
              '已整理',
            ],
            [
              'LangGraph 中的持久化与中断恢复',
              'LangChain Docs',
              '11月24日',
              '已整理',
            ],
          ].map((a) => (
            <Card className="article-card" key={a[0]} styles={{ body: { padding: 15 } }}>
              <div className="article-top">
                <span className="source-logo">{a[1][0]}</span>
                <Status type={a[3] === '已整理' ? 'ready' : 'waiting'}>
                  {a[3]}
                </Status>
              </div>
              <h3>{a[0]}</h3>
              <p>
                深入介绍相关技术原理、适用场景与落地过程中需要注意的工程细节……
              </p>
              <div className="article-meta">
                <span>
                  <Icon name="globe" size={13} />
                  {a[1]}
                </span>
                <span>{a[2]}</span>
              </div>
              <div className="article-actions">
                <Button type="text" size="small">预览</Button>
                <Button type="text" size="small">查看过程</Button>
                <Button type="link" size="small" className="primary-text">
                  {a[3] === '已整理' ? '打开文章' : '整理'}
                </Button>
              </div>
            </Card>
          ))}
        </div>
      </div>
    </div>
  )
}
