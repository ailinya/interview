import { Alert, Button, Checkbox, Empty, Input, Modal, Tag } from 'antd'
import { useRef, useState } from 'react'
import { describeApiError, isAborted } from '../../../services/apiClient'
import { useRequestLifetime } from '../../collection/collectionHooks'
import { DocumentDialog } from '../../library/knowledge-base/DocumentDialog'
import type { DocumentApi } from '../../library/knowledge-base/documentApi'
import type { InterviewCreate } from '../interviewApi'
import { difficultyLabels, type Question, type QuestionApi, type QuestionGeneration,
  type QuestionSet } from '../questionApi'

type QuestionCitation = Question['citations'][number]

function timeLabel(milliseconds: number) {
  const seconds = Math.floor(milliseconds / 1000)
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

function citationLocation(citation: QuestionCitation) {
  if (citation.sourceType === 'video') return `${timeLabel(citation.startMs)}–${timeLabel(citation.endMs)}`
  if (citation.pageNumber) return `第 ${citation.pageNumber} 页`
  return citation.headingPath.join(' / ')
}

export function QuestionGenerationResults({ generation, api, documents, onStartInterview }: {
  generation: QuestionGeneration
  api: QuestionApi
  documents: DocumentApi
  onStartInterview: (input: InterviewCreate, idempotencyKey: string) => Promise<void>
}) {
  const [selection, setSelection] = useState(() => new Set(generation.questions.map(({ id }) => id)))
  const [saved, setSaved] = useState<Set<string>>(() => new Set())
  const [working, setWorking] = useState('')
  const [error, setError] = useState('')
  const [editingSet, setEditingSet] = useState(false)
  const [setName, setSetName] = useState('')
  const [setSaveError, setSetSaveError] = useState('')
  const [savedSet, setSavedSet] = useState<QuestionSet>()
  const [citation, setCitation] = useState<QuestionCitation>()
  const [openingSource, setOpeningSource] = useState(false)
  const busy = useRef(false)
  const requestKeys = useRef(new Map<string, string>())
  const lifetime = useRequestLifetime()
  const selected = generation.questions.filter((question) => selection.has(question.id))
  const questionIds = selected.map(({ id }) => id)

  async function run(scope: string, action: (key: string) => Promise<void>, onError = setError) {
    if (busy.current) return
    busy.current = true
    setWorking(scope)
    onError('')
    const key = requestKeys.current.get(scope) ?? crypto.randomUUID()
    requestKeys.current.set(scope, key)
    const signal = lifetime.current?.signal
    try {
      await action(key)
      requestKeys.current.delete(scope)
    } catch (failure) {
      if (!signal?.aborted && !isAborted(failure)) onError(describeApiError(failure))
    } finally {
      busy.current = false
      if (!signal?.aborted) setWorking('')
    }
  }

  function saveQuestion(id: string) {
    const signal = lifetime.current?.signal
    void run(`question:${id}`, async (key) => {
      await api.saveQuestion(id, key)
      if (!signal?.aborted) setSaved((current) => new Set(current).add(id))
    })
  }

  function saveSet() {
    const name = setName.trim()
    if (!name || !questionIds.length) return
    const signal = lifetime.current?.signal
    const body = { name, questionIds }
    void run(`set:${JSON.stringify(body)}`, async (key) => {
      const set = await api.createSet(body, key)
      if (!signal?.aborted) {
        setSavedSet(set)
        setEditingSet(false)
      }
    }, setSetSaveError)
  }

  function openSet() {
    setSetName('')
    setSetSaveError('')
    setEditingSet(true)
  }

  function startInterview(input: InterviewCreate) {
    void run(`interview:${JSON.stringify(input)}`, (key) => onStartInterview(input, key))
  }

  if (!generation.questions.length) return <section className="form-card">
    <h2>出题结果</h2><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本次未生成可用题目" />
  </section>

  return <section className="form-card personal-question-results" aria-labelledby="question-results">
    <header className="personal-question-actions">
      <h2 id="question-results">出题结果</h2>
      <span className="question-selection" aria-live="polite">已选 {questionIds.length} / {generation.questions.length} 题</span>
      <Button disabled={!questionIds.length || !!working} onClick={openSet}>保存题集</Button>
      <Button type="primary" disabled={!questionIds.length || !!working}
        loading={working.startsWith('interview:')}
        onClick={() => startInterview({ sourceType: 'generation', generationId: generation.id, questionIds })}>开始面试</Button>
    </header>
    {error && <Alert type="error" showIcon title={error} />}
    {savedSet && <Alert type="success" showIcon title={`已保存题集「${savedSet.name}」 · ${savedSet.questionCount} 题`}
      action={<Button size="small" disabled={!!working}
        onClick={() => startInterview({ sourceType: 'question_set', questionSetId: savedSet.id })}>开始此题集</Button>}
      closable onClose={() => setSavedSet(undefined)} />}
    <ol className="personal-question-list">
      {generation.questions.map((question, index) => <li key={question.id}>
        <div className="personal-question-actions">
          <Checkbox checked={selection.has(question.id)} disabled={!!working} aria-label={`选择第 ${index + 1} 题`}
            onChange={(event) => {
              const next = new Set(selection)
              if (event.target.checked) next.add(question.id)
              else next.delete(question.id)
              setSelection(next)
            }}>第 {index + 1} 题</Checkbox>
          <Tag>{question.questionType}</Tag><Tag>{difficultyLabels[question.difficulty]}</Tag>
          <Button size="small" disabled={saved.has(question.id) || !!working} loading={working === `question:${question.id}`}
            onClick={() => saveQuestion(question.id)}>{saved.has(question.id) ? '已保存' : '保存此题'}</Button>
        </div>
        <h3>{question.prompt}</h3>
        {!!question.knowledgePoints.length && <p>考查点 · {question.knowledgePoints.join('、')}</p>}
        <details><summary>参考答案与评分标准</summary>
          <p>{question.referenceAnswer}</p>
          <ul>{question.gradingCriteria.map(({ name, description }, criteriaIndex) =>
            <li key={`${name}:${criteriaIndex}`}><strong>{name}</strong><p>{description}</p></li>)}</ul>
        </details>
        {!!question.citations.length && <div className="personal-question-actions" aria-label="资料引用">
          {question.citations.map((source, sourceIndex) =>
            <Button key={source.id} type="link" size="small" onClick={() => setCitation(source)}>
              [{source.number ?? sourceIndex + 1}] {source.title}
            </Button>)}
        </div>}
      </li>)}
    </ol>
    {editingSet && <Modal open title="保存题集" okText="保存" cancelText="取消"
      onCancel={() => { if (!working) setEditingSet(false) }} onOk={saveSet}
      okButtonProps={{ disabled: !setName.trim() }} confirmLoading={!!working}>
      <label htmlFor="p3-question-set-name">题集名称</label>
      <Input id="p3-question-set-name" maxLength={120} value={setName} disabled={!!working}
        onChange={(event) => setSetName(event.target.value)} />
      <p>按当前题目顺序保存所选 {questionIds.length} 题。</p>
      {setSaveError && <Alert type="error" showIcon title={setSaveError} />}
    </Modal>}
    {citation && !openingSource && <Modal open title={citation.title} cancelText="关闭"
      okText={citation.sourceType === 'video' ? '定位原视频' : '查看原文'}
      onCancel={() => setCitation(undefined)} onOk={() => setOpeningSource(true)}>
      {citationLocation(citation) && <p>{citationLocation(citation)}</p>}
      <blockquote className="citation-excerpt">{citation.excerpt}</blockquote>
    </Modal>}
    {citation && openingSource && <DocumentDialog api={documents} title={citation.title} initialMode="preview"
      target={{
        id: citation.documentId,
        citation: { documentVersionId: citation.documentVersionId, chunkId: citation.chunkId },
        ...(citation.sourceType === 'video' ? { startMs: citation.startMs } :
          { pageNumber: citation.pageNumber ?? undefined, headingPath: citation.headingPath }),
      }}
      onClose={() => setOpeningSource(false)} />}
  </section>
}
