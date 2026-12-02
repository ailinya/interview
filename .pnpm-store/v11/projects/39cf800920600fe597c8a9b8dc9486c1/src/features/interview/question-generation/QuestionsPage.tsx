import { Button, Input, InputNumber, Segmented } from 'antd'
import { useState } from 'react'
import { Icon } from '../../../components/Icon'

export default function QuestionsPage({ onStart }: { onStart: () => void }) {
  const [source, setSource] = useState('knowledge')
  const [count, setCount] = useState<number | null>(5)
  const [difficulty, setDifficulty] = useState('进阶')
  const [generated, setGenerated] = useState(false)
  return (
    <div className="generic-page">
      <div className="page-heading">
        <div>
          <span className="eyebrow">模拟面试</span>
          <h1>AI 出题</h1>
          <p>选择资料并设定面试背景，生成一套有依据、可追溯的专题题目。</p>
        </div>
        <span className="step-note">设置来源与要求 → 生成题目 → 开始面试</span>
      </div>
      <div className="question-layout">
        <main>
          <section className="form-card">
            <div className="number-title">
              <span>1</span>
              <div>
                <h2>选择出题来源</h2>
                <p>题目与参考回答将严格依据所选资料生成</p>
              </div>
            </div>
            <Segmented
              className="source-tabs"
              aria-label="选择出题来源"
              block
              value={source}
              onChange={setSource}
              options={[
                { value: 'knowledge', label: '知识库', icon: <Icon name="logo" size={18} /> },
                { value: 'article', label: '单篇资料', icon: <Icon name="file" size={18} /> },
                { value: 'web', label: '网页链接', icon: <Icon name="link" size={18} /> },
                { value: 'video', label: '视频', icon: <Icon name="video" size={18} /> },
              ]}
            />
            <div className="select-card">
              <div className="select-logo">
                <Icon name="logo" size={20} />
              </div>
              <div>
                <span>当前知识库</span>
                <strong>AI 学习资料</strong>
                <small>4 份资料可用 · 1 份处理中</small>
              </div>
              <Button type="link" size="small">
                更换 <Icon name="chevron" size={14} />
              </Button>
            </div>
          </section>
          <section className="form-card">
            <div className="number-title">
              <span>2</span>
              <div>
                <h2>出题设置</h2>
                <p>提供背景可以让题目更贴近你的目标</p>
              </div>
            </div>
            <label className="field-label">
              面试背景 <span>选填</span>
              <Input.TextArea
                placeholder="例如：面试 Python 后端岗位，有两年经验，侧重 LangGraph 工作流和异常恢复"
                defaultValue="面试 AI 应用开发岗位，有两年后端经验，重点考察 RAG 系统设计与工程实践。"
              />
            </label>
            <div className="setting-row">
              <div>
                <label htmlFor="question-count">主问题数量</label>
                <InputNumber
                  id="question-count"
                  className="question-count"
                  min={1}
                  precision={0}
                  value={count}
                  onChange={setCount}
                  onBlur={() => setCount((value) => Math.max(1, value ?? 1))}
                />
              </div>
              <div>
                <span className="setting-label">难度</span>
                <Segmented
                  aria-label="难度"
                  block
                  options={['基础', '进阶', '挑战']}
                  value={difficulty}
                  onChange={setDifficulty}
                />
              </div>
            </div>
          </section>
        </main>
        <aside
          className={`generate-summary ${generated ? 'is-generated' : ''}`}
        >
          <div className="summary-art">
            <Icon name={generated ? 'check' : 'spark'} size={30} />
          </div>
          <h2>{generated ? '题目已生成' : '准备生成题目'}</h2>
          <p>
            {generated
              ? '题单包含主问题、考查点和参考答案，可以开始本次录音面试。'
              : 'AI 将分析所选资料，根据面试背景生成结构化题单。'}
          </p>
          <div className="summary-list">
            <div>
              <span>资料范围</span>
              <b>AI 学习资料</b>
            </div>
            <div>
              <span>主问题</span>
              <b>{count ?? 1} 题</b>
            </div>
            <div>
              <span>难度</span>
              <b>{difficulty}</b>
            </div>
          </div>
          {generated ? (
            <Button type="primary" block className="generate-button" onClick={onStart}>
              <Icon name="mic" size={18} />
              开始面试
            </Button>
          ) : (
            <Button
              className="generate-button"
              onClick={() => setGenerated(true)}
            >
              <Icon name="spark" size={18} />
              生成题目
            </Button>
          )}
          <small>
            {generated ? '预计用时 20–30 分钟' : '预计需要 20–40 秒'}
          </small>
        </aside>
      </div>
    </div>
  )
}
