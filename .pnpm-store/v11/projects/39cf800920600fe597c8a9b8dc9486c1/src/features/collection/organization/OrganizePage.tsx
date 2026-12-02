import { Button, Checkbox, Empty, Input, Segmented, Select } from 'antd'
import { useState } from 'react'
import { Icon } from '../../../components/Icon'
import { Status } from '../../../components/Status'

export default function OrganizePage() {
  const [tab, setTab] = useState<'start' | 'all'>('start')
  const [selected, setSelected] = useState([0, 1])
  const [editorOpen, setEditorOpen] = useState(false)
  const [formatted, setFormatted] = useState(false)
  const [articles, setArticles] = useState([
    '构建生产级 RAG 系统的十个关键实践',
    '混合搜索：完整技术指南',
    'LangGraph 中的持久化与中断恢复',
    '提示词设计的系统方法',
  ])
  const [deleteSelection, setDeleteSelection] = useState<string[]>([])
  if (editorOpen)
    return (
      <div className="markdown-page">
        <div className="editor-page-head">
          <div className="editor-crumb">
            <Button type="link" size="small" onClick={() => setEditorOpen(false)}>整理</Button>
            <Icon name="chevron" size={12} />
            <span>生产级 RAG 系统的设计与优化实践</span>
          </div>
          <div className="editor-title-row">
            <div>
              <Input variant="borderless" aria-label="文章标题" defaultValue="生产级 RAG 系统的设计与优化实践" />
              <p>自动保存于刚刚 · Markdown</p>
            </div>
            <div className="editor-actions">
              <Button
                className={`format-button ${formatted ? 'formatted' : ''}`}
                onClick={() => {
                  setFormatted(true)
                  window.setTimeout(() => setFormatted(false), 1800)
                }}
              >
                <Icon name={formatted ? 'check' : 'spark'} size={16} />
                {formatted ? '排版完成' : '一键排版'}
              </Button>
              <Button>预览</Button>
              <Button type="primary">保存文章</Button>
            </div>
          </div>
        </div>
        <div className="rich-editor-shell">
          <div className="rich-toolbar">
            <Select
              aria-label="段落样式"
              className="paragraph-style"
              size="small"
              virtual={false}
              defaultValue="正文"
              options={['正文', '标题 1', '标题 2', '标题 3'].map((value) => ({ value }))}
            />
            <span className="toolbar-divider" />
            <Button type="text" size="small" title="粗体">
              <b>B</b>
            </Button>
            <Button type="text" size="small" title="斜体">
              <i>I</i>
            </Button>
            <Button type="text" size="small" title="下划线">
              <u>U</u>
            </Button>
            <Button type="text" size="small" title="删除线">
              <s>S</s>
            </Button>
            <span className="toolbar-divider" />
            <Button type="text" size="small" title="无序列表">≡</Button>
            <Button type="text" size="small" title="有序列表">1.</Button>
            <Button type="text" size="small" title="引用">“</Button>
            <Button type="text" size="small" title="代码">{`</>`}</Button>
            <span className="toolbar-divider" />
            <Button type="text" size="small" title="插入链接">
              <Icon name="link" size={15} />
            </Button>
            <Button type="text" size="small" title="插入图片">
              <Icon name="file" size={15} />
            </Button>
            <span className="toolbar-spacer" />
            <span className="word-count">1,286 字</span>
            <Button type="text" size="small" title="更多">
              <Icon name="more" size={16} />
            </Button>
          </div>
          <article
            className={`rich-canvas ${formatted ? 'format-flash' : ''}`}
            contentEditable
            suppressContentEditableWarning
          >
            <h1>生产级 RAG 系统的设计与优化实践</h1>
            <p className="lead">
              从检索策略、数据处理到质量评估，构建稳定可靠的企业级检索增强生成系统。
            </p>
            <h2>一、检索策略设计</h2>
            <p>
              生产级 RAG
              系统需要兼顾语义相关性与关键词精确度。实践中可以结合向量检索与
              BM25，通过混合召回扩大候选范围。
            </p>
            <blockquote>
              混合召回能兼顾关键词的精确性与语义检索的泛化能力，在技术文档与混合类型资料中表现稳定。
            </blockquote>
            <h2>二、数据切分与索引</h2>
            <p>
              相较于固定长度切分，语义分块能够更好地保留上下文完整性，并减少无关片段进入检索结果。建议重点关注：
            </p>
            <ul>
              <li>按语义边界与文档结构进行切分；</li>
              <li>为每个片段保留标题、章节和来源元数据；</li>
              <li>根据实际查询长度动态调整召回数量。</li>
            </ul>
            <h2>三、重排序与质量评估</h2>
            <p>
              在召回阶段之后加入
              reranker，并持续评估命中率、答案忠实度和引用准确性。通过离线评测集与线上反馈形成持续优化闭环。
            </p>
            <hr />
            <h3>参考来源</h3>
            <ol>
              <li>
                <a>构建生产级 RAG 系统的十个关键实践</a>
              </li>
              <li>
                <a>混合搜索：完整技术指南</a>
              </li>
            </ol>
          </article>
          <div className="editor-status">
            <span>
              <Icon name="check" size={13} />
              内容已自动保存
            </span>
            <span>最后编辑：刚刚</span>
          </div>
        </div>
      </div>
    )
  return (
    <div className="generic-page">
      <div className="page-heading with-tabs">
        <div>
          <span className="eyebrow">资料采集</span>
          <h1>整理</h1>
        </div>
        <Segmented<'start' | 'all'>
          aria-label="文章视图"
          value={tab}
          onChange={setTab}
          options={[
            { value: 'start', label: '开始整理' },
            { value: 'all', label: '所有文章' },
          ]}
        />
      </div>
      {tab === 'start' ? (
        <div className="organize-shell">
          <section className="source-picker">
            <div className="panel-head">
              <div>
                <h2>选择素材</h2>
                <p>从已整理的文章中选择本次写作依据</p>
              </div>
              <span>{selected.length} 篇已选</span>
            </div>
            <div className="picker-tools">
              <Input
                className="search-box"
                prefix={<Icon name="search" size={16} />}
                aria-label="搜索素材"
                placeholder="搜索素材"
              />
              <Button className="filter-chip">
                全部 <Icon name="down" size={12} />
              </Button>
            </div>
            <div className="source-list">
              {articles.map((a, i) => (
                <div
                  className={`source-item ${selected.includes(i) ? 'checked' : ''}`}
                  key={a}
                >
                  <Checkbox
                    checked={selected.includes(i)}
                    onChange={() =>
                      setSelected((s) =>
                        s.includes(i) ? s.filter((x) => x !== i) : [...s, i],
                      )
                    }
                  >
                    <span className="source-description">
                      <strong>{a}</strong>
                      <small>
                        <Icon name="globe" size={12} />
                        {i % 2 ? 'InfoQ' : 'LangChain Blog'} ·{' '}
                        {i < 2 ? '未使用' : '已使用'}
                      </small>
                    </span>
                  </Checkbox>
                  <Button
                    type="text"
                    size="small"
                    aria-label={`查看${a}`}
                    icon={<Icon name="chevron" size={15} />}
                  />
                </div>
              ))}
            </div>
          </section>
          <section className="generated-panel">
            <div className="panel-head">
              <div>
                <h2>整理结果</h2>
                <p>素材选择后，系统将自动生成 Markdown 文章</p>
              </div>
              <Status type="ready">已完成</Status>
            </div>
            <div className="generation-steps">
              <div className="done">
                <span>
                  <Icon name="check" size={13} />
                </span>
                <div>
                  <b>读取素材</b>
                  <small>已分析 {selected.length} 篇文章</small>
                </div>
              </div>
              <i />
              <div className="done">
                <span>
                  <Icon name="check" size={13} />
                </span>
                <div>
                  <b>生成文章</b>
                  <small>结构与引用已整理</small>
                </div>
              </div>
              <i />
              <div className="done">
                <span>
                  <Icon name="check" size={13} />
                </span>
                <div>
                  <b>等待审核</b>
                  <small>请打开文章确认内容</small>
                </div>
              </div>
            </div>
            <Button
              className="generated-document"
              type="text"
              onClick={() => setEditorOpen(true)}
            >
              <div className="generated-doc-icon">
                <Icon name="doc" size={22} />
              </div>
              <div>
                <span>已生成 Markdown</span>
                <h3>生产级 RAG 系统的设计与优化实践</h3>
                <p>1,286 字 · 3 个章节 · 引用 {selected.length} 篇素材</p>
              </div>
              <Icon name="chevron" size={19} />
            </Button>
            <div className="open-hint">
              <Icon name="spark" size={15} />
              <span>点击上方文章，将在新页面使用富文本编辑器打开</span>
            </div>
          </section>
        </div>
      ) : (
        <div className="all-articles">
          <div className="article-manage-bar">
            <Checkbox
              className="select-all"
              checked={articles.length > 0 && deleteSelection.length === articles.length}
              indeterminate={deleteSelection.length > 0 && deleteSelection.length < articles.length}
              onChange={(event) => setDeleteSelection(event.target.checked ? [...articles] : [])}
            >
              全选
            </Checkbox>
            <Input
              className="search-box"
              prefix={<Icon name="search" size={17} />}
              aria-label="搜索所有文章"
              placeholder="搜索所有文章"
            />
            <Button className="filter-chip">
              全部类型 <Icon name="down" size={12} />
            </Button>
            <span className="article-total">共 {articles.length} 篇</span>
            <Button
              danger className="delete-button"
              disabled={!deleteSelection.length}
              onClick={() => {
                setArticles((items) =>
                  items.filter((item) => !deleteSelection.includes(item)),
                )
                setDeleteSelection([])
              }}
            >
              删除所选
              {deleteSelection.length > 0
                ? `（${deleteSelection.length}）`
                : ''}
            </Button>
            <Button
              danger className="delete-all-button"
              disabled={!articles.length}
              onClick={() => {
                setArticles([])
                setDeleteSelection([])
              }}
            >
              删除全部
            </Button>
          </div>
          {articles.length > 0 ? (
            articles.map((a, i) => (
              <div
                className={`saved-article managed ${deleteSelection.includes(a) ? 'selected' : ''}`}
                key={a}
              >
                <Checkbox
                  className="article-check"
                  aria-label={`选择${a}`}
                  checked={deleteSelection.includes(a)}
                  onChange={(event) => {
                    const checked = event.target.checked
                    setDeleteSelection((items) =>
                      checked ? [...items, a] : items.filter((item) => item !== a),
                    )
                  }}
                />
                <div className="saved-icon">
                  <Icon name="doc" size={20} />
                </div>
                <div>
                  <h3>{a}</h3>
                  <p>
                    {i < 2 ? '生成文章 · 使用 2 篇素材' : '采集文章'} · 更新于 2
                    天前
                  </p>
                </div>
                <Status type="ready">已保存</Status>
                <Button
                  onClick={() => setEditorOpen(true)}
                >
                  打开
                </Button>
                <Button
                  danger className="single-delete"
                  title="删除文章"
                  onClick={() => {
                    setArticles((items) => items.filter((item) => item !== a))
                    setDeleteSelection((items) =>
                      items.filter((item) => item !== a),
                    )
                  }}
                >
                  删除
                </Button>
              </div>
            ))
          ) : (
            <Empty
              className="empty-articles"
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <>
                  <h3>暂无文章</h3>
                  <p>整理并保存的文章会显示在这里。</p>
                </>
              }
            />
          )}
        </div>
      )}
    </div>
  )
}
