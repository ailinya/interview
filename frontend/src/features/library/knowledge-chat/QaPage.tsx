import { Button, Input } from 'antd'
import { useState } from 'react'
import { Icon } from '../../../components/Icon'

export default function QaPage() {
  const [text, setText] = useState('')
  const [messages, setMessages] = useState(1)
  return (
    <div className="generic-page qa-page">
      <div className="page-heading">
        <div>
          <span className="eyebrow">资料库</span>
          <h1>智能问答</h1>
          <p>基于指定资料范围回答问题，每条结论均可追溯原文。</p>
        </div>
        <Button>
          <Icon name="plus" size={16} />
          新对话
        </Button>
      </div>
      <div className="qa-shell">
        <aside className="chat-list">
          <div className="chat-label">最近对话</div>
          {[
            'RAG 系统如何优化召回率？',
            'LangGraph 状态持久化',
            '提示词设计原则',
          ].map((x, i) => (
            <div className={`chat-item ${i === 0 ? 'active' : ''}`} key={x}>
              <Icon name="message" size={15} />
              <div>
                <strong>{x}</strong>
                <small>{i === 0 ? '刚刚' : '昨天'}</small>
              </div>
            </div>
          ))}
        </aside>
        <main className="chat-main">
          <div className="scope-pill">
            <Icon name="logo" size={15} />
            <span>AI 学习资料</span>
            <b>4 份可用资料</b>
            <Icon name="down" size={14} />
          </div>
          <div className="conversation">
            <div className="user-bubble">RAG 系统如何优化召回率？</div>
            <div className="ai-answer">
              <div className="ai-mark">
                <Icon name="spark" size={18} />
              </div>
              <div>
                <p>
                  优化 RAG 的召回率可以从
                  <strong>检索策略、数据切分与查询改写</strong>三个层面入手：
                </p>
                <ol>
                  <li>
                    <b>结合稠密与稀疏检索</b>，利用向量语义匹配与 BM25
                    关键词匹配的互补性。
                  </li>
                  <li>
                    <b>使用语义分块</b>替代固定长度切分，保留上下文完整性。
                  </li>
                  <li>
                    <b>加入查询扩展和重排序</b>，先扩大候选集，再用 reranker
                    精排。
                  </li>
                </ol>
                <div className="citations">
                  <Button>
                    <span>1</span>智能体工程实践.pdf · 第 18 页
                  </Button>
                  <Button>
                    <span>2</span>提示词设计手册.md · 检索优化
                  </Button>
                </div>
              </div>
            </div>
            {messages > 1 && (
              <>
                <div className="user-bubble">混合检索适合什么场景？</div>
                <div className="ai-answer">
                  <div className="ai-mark">
                    <Icon name="spark" size={18} />
                  </div>
                  <div>
                    <p>
                      当资料同时包含专业术语、产品型号等精确关键词，以及需要语义理解的自然语言描述时，混合检索效果通常更稳定。
                    </p>
                  </div>
                </div>
              </>
            )}
          </div>
          <div className="composer">
            <div className="composer-scope">
              <span>本轮范围</span>
              <Button>
                AI 学习资料 · 全部可用资料 <Icon name="down" size={12} />
              </Button>
            </div>
            <div className="composer-row">
              <Input.TextArea
                variant="borderless"
                aria-label="输入问题"
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="继续提问，或输入你想了解的内容…"
              />
              <Button
                type="primary"
                aria-label="发送问题"
                icon={<Icon name="arrow" size={18} />}
                className="send"
                onClick={() => {
                  if (text.trim()) {
                    setMessages(2)
                    setText('')
                  }
                }}
              />
            </div>
            <small>内容由 AI 生成，请结合引用原文判断。</small>
          </div>
        </main>
        <aside className="reference-panel">
          <div className="reference-head">
            <b>引用原文</b>
            <Button type="text" size="small" aria-label="更多引用操作" icon={<Icon name="more" size={17} />} />
          </div>
          <div className="ref-doc">
            <span>PDF · 第 18 页</span>
            <h3>智能体工程实践</h3>
            <p>
              在企业级检索系统中，单一向量检索容易遗漏包含精确实体的段落。实践中常将
              BM25 与向量召回结果按权重融合，并使用交叉编码器进行二次排序。
            </p>
            <div className="highlight">
              混合召回能兼顾关键词的精确性与语义检索的泛化能力，在技术文档与混合类型资料中表现稳定。
            </div>
            <Button type="link" size="small" className="text-link">
              打开原文件 <Icon name="arrow" size={14} />
            </Button>
          </div>
        </aside>
      </div>
    </div>
  )
}
