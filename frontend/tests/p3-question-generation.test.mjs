import assert from 'node:assert/strict'
import { test } from 'node:test'

test('generation submits a position, a candidate and the chosen knowledge scope and retries the original job', async () => {
  const { createQuestionApi } = await import('../src/features/interview/questionApi.ts')
  const requests = []
  const api = createQuestionApi(async (...args) => requests.push(args))
  const input = { positionId: 'position-1', candidateId: 'candidate-1',
    source: { type: 'folder', folderId: 'folder-1' }, count: 3, difficulty: 'medium' }
  const signal = new AbortController().signal

  await api.generate(input, 'generation-key')
  await api.generation('task/1', signal)
  await api.retryGeneration('task/1', 'retry-key')

  assert.deepEqual(requests, [
    ['/questions/generations', { method: 'POST', body: input, idempotencyKey: 'generation-key' }],
    ['/questions/generations/task%2F1', { signal }],
    ['/questions/generations/task%2F1/retry', { method: 'POST', idempotencyKey: 'retry-key' }],
  ])
})

test('interview navigation exposes recruitment, question management and reports', async () => {
  const { modules, restoreWorkspacePage } = await import('../src/app/workspace/navigation.ts')
  const interview = modules.find(({ key }) => key === 'interview')
  assert.deepEqual(interview.pages.map(({ label }) => label), ['岗位管理', '候选人', 'AI 出题', '报告'])
  assert.equal(restoreWorkspacePage('records'), 'reports')
  assert.equal(restoreWorkspacePage('candidates'), 'candidates')
  assert.equal(restoreWorkspacePage(null), 'knowledge')
})

test('recruitment scopes eligible candidates by position and uploads a resume as multipart', async () => {
  const { createRecruitmentApi } = await import('../src/features/interview/recruitment/recruitmentApi.ts')
  const requests = []
  const api = createRecruitmentApi(async (...args) => requests.push(args))
  const signal = new AbortController().signal
  const file = new File(['resume'], 'resume.docx', { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' })

  await api.candidates({ positionId: 'position/1', parseStatus: 'succeeded' }, 'page/2', signal)
  await api.uploadCandidate({ name: '候选人', email: 'candidate@example.com', positionId: 'position/1', file }, 'upload-key', signal)
  await api.retryCandidate('candidate/1', 'retry-key', signal)
  await api.updatePositionStatus('position/1', 'started', signal)

  assert.deepEqual(requests[0], ['/candidates?limit=20&cursor=page%2F2&positionId=position%2F1&parseStatus=succeeded', { signal }])
  const [path, { body, ...options }] = requests[1]
  assert.equal(path, '/candidates')
  assert.deepEqual(options, { method: 'POST', idempotencyKey: 'upload-key', signal })
  assert.deepEqual([...body.entries()], [['name', '候选人'], ['email', 'candidate@example.com'], ['positionId', 'position/1'], ['file', file]])
  assert.deepEqual(requests.slice(2), [
    ['/candidates/candidate%2F1/retry', { method: 'POST', idempotencyKey: 'retry-key', signal }],
    ['/positions/position%2F1', { method: 'PATCH', body: { status: 'started' }, signal }],
  ])
})

test('saving a generated question and creating a question set use different operations and preserve order', async () => {
  const { createQuestionApi } = await import('../src/features/interview/questionApi.ts')
  const requests = []
  const api = createQuestionApi(async (...args) => requests.push(args))

  await api.saveQuestion('question-2', 'question-key')
  await api.createSet({ name: '数据库基础', questionIds: ['question-2', 'question-1'] }, 'set-key')

  assert.deepEqual(requests, [
    ['/saved-questions', { method: 'POST', body: { questionId: 'question-2' }, idempotencyKey: 'question-key' }],
    ['/question-sets', { method: 'POST', body: { name: '数据库基础', questionIds: ['question-2', 'question-1'] }, idempotencyKey: 'set-key' }],
  ])
})

test('starting an interview sends selected questions in order and reads the resulting session by ID', async () => {
  const { createInterviewApi } = await import('../src/features/interview/interviewApi.ts')
  const requests = []
  const api = createInterviewApi(async (...args) => requests.push(args))
  const body = { sourceType: 'generation', generationId: 'generation', questionIds: ['q2', 'q1'] }
  const signal = new AbortController().signal

  await api.start(body, 'start-key')
  await api.detail('session/1', signal)

  assert.deepEqual(requests, [
    ['/interviews', { method: 'POST', idempotencyKey: 'start-key', body }],
    ['/interviews/session%2F1', { signal }],
  ])
})

test('text answer retries reuse the same interview question PUT resource and text', async () => {
  const { createInterviewApi } = await import('../src/features/interview/interviewApi.ts')
  const requests = []
  const api = createInterviewApi(async (...args) => requests.push(args))
  const answer = { mode: 'text', text: '先解释 MVCC。\n再说明快照可见性。' }
  const signal = new AbortController().signal

  await api.submitAnswer('session/1', 'snapshot/2', answer, signal)
  await api.submitAnswer('session/1', 'snapshot/2', answer, signal)

  const request = ['/interviews/session%2F1/questions/snapshot%2F2/answer', { method: 'PUT', body: answer, signal }]
  assert.deepEqual(requests, [request, request])
})

test('recordings upload with scoped multipart fields and submit a reference to the saved audio', async () => {
  const { createInterviewApi } = await import('../src/features/interview/interviewApi.ts')
  const requests = []
  const api = createInterviewApi(async (...args) => requests.push(args))
  const file = new Blob(['recording'], { type: 'audio/webm' })
  const signal = new AbortController().signal

  await api.uploadAudio('session', 'snapshot', file, 'answer.webm', 'upload-key', signal)
  await api.submitAnswer('session', 'snapshot', { mode: 'audio', audioId: 'audio-1' }, signal)
  await api.audioContent('audio-1', signal)

  const [path, { body, ...options }] = requests[0]
  assert.equal(path, '/audio')
  assert.deepEqual(options, { method: 'POST', idempotencyKey: 'upload-key', signal })
  assert.deepEqual([...body.keys()], ['interviewId', 'interviewQuestionId', 'file'])
  assert.equal(body.get('interviewId'), 'session')
  assert.equal(body.get('interviewQuestionId'), 'snapshot')
  assert.equal(body.get('file').name, 'answer.webm')
  assert.equal(body.get('file').type, 'audio/webm')
  assert.deepEqual(requests.slice(1), [
    ['/interviews/session/questions/snapshot/answer', { method: 'PUT', body: { mode: 'audio', audioId: 'audio-1' }, signal }],
    ['/audio/audio-1/content', { responseType: 'blob', signal }],
  ])
})

test('review operations use the existing session and saved answer identifiers', async () => {
  const { createInterviewApi } = await import('../src/features/interview/interviewApi.ts')
  const requests = []
  const api = createInterviewApi(async (...args) => requests.push(args))
  const signal = new AbortController().signal

  await api.finish('session/1', signal)
  await api.evaluation('eval/1', signal)
  await api.retryEvaluation('eval/1', 'evaluation-retry', signal)
  await api.retryTranscription('answer/1', 'transcript-retry', signal)
  await api.correctTranscript('answer/1', '修正后的内容', signal)

  assert.deepEqual(requests, [
    ['/interviews/session%2F1/finish', { method: 'POST', signal }],
    ['/evaluations/eval%2F1', { signal }],
    ['/evaluations/eval%2F1/retry', { method: 'POST', idempotencyKey: 'evaluation-retry', signal }],
    ['/answers/answer%2F1/transcription/retry', { method: 'POST', idempotencyKey: 'transcript-retry', signal }],
    ['/answers/answer%2F1/transcript', { method: 'PUT', body: { text: '修正后的内容' }, signal }],
  ])
})
