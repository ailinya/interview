import { Alert, Button } from 'antd'
import { useEffect, useRef, useState } from 'react'
import type { AudioRecording } from '../interviewApi'

const MAX_DURATION = 600_000
const MAX_BYTES = 20 * 1024 * 1024
const mediaTypes = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4']

export type AudioDraft = {
  blob: Blob
  filename: string
  durationMs: number
  uploadKey: string
  uploaded?: AudioRecording
}

type Capture = {
  stream?: MediaStream
  recorder?: MediaRecorder
  timer?: number
  deadline?: number
  startedAt: number
  stoppedAt?: number
  size: number
  chunks: Blob[]
}

function release(capture: Capture) {
  window.clearInterval(capture.timer)
  window.clearTimeout(capture.deadline)
  if (capture.recorder?.state === 'recording') capture.recorder.stop()
  for (const track of capture.stream?.getTracks() ?? []) track.stop()
}

export function durationLabel(ms: number) {
  const seconds = Math.floor(ms / 1000)
  return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`
}

export function useAudioObjectUrl(blob?: Blob) {
  const [url, setUrl] = useState<string>()
  useEffect(() => {
    if (!blob) {
      setUrl(undefined)
      return
    }
    const next = URL.createObjectURL(blob)
    setUrl(next)
    return () => URL.revokeObjectURL(next)
  }, [blob])
  return url
}

function microphoneError(error: unknown) {
  if (error instanceof DOMException) {
    if (error.name === 'NotAllowedError' || error.name === 'SecurityError') return '麦克风权限被拒绝，请在浏览器地址栏允许后重试'
    if (error.name === 'NotFoundError') return '未检测到麦克风，请连接设备后重试'
    if (error.name === 'NotReadableError') return '暂时无法使用麦克风，请检查设备是否被其他应用占用'
  }
  return '无法开始录音，请检查麦克风后重试'
}

export function AnswerRecorder({ draft, disabled, onRecorded, onCapturing }: {
  draft?: AudioDraft
  disabled: boolean
  onRecorded: (draft: AudioDraft) => void
  onCapturing: (capturing: boolean) => void
}) {
  const [state, setState] = useState<'idle' | 'permission' | 'recording' | 'stopping'>('idle')
  const [elapsed, setElapsed] = useState(0)
  const [error, setError] = useState('')
  const active = useRef<Capture | null>(null)
  const url = useAudioObjectUrl(draft?.blob)

  useEffect(() => () => {
    const capture = active.current
    active.current = null
    if (capture) release(capture)
    onCapturing(false)
  }, [onCapturing])

  function finish(capture: Capture, failure = '') {
    if (active.current !== capture) return
    active.current = null
    release(capture)
    setState('idle')
    setError(failure)
    onCapturing(false)
  }

  function stop(capture: Capture) {
    if (active.current !== capture || capture.recorder?.state !== 'recording') return
    capture.stoppedAt = performance.now()
    setState('stopping')
    capture.recorder.stop()
  }

  async function record() {
    if (active.current || disabled) return
    setError('')
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('当前环境无法使用录音，请通过安全连接打开页面，或切换为文字作答')
      return
    }
    const mimeType = mediaTypes.find((mediaType) => MediaRecorder.isTypeSupported(mediaType))
    if (!mimeType) {
      setError('此浏览器未提供可上传的 WebM 或 MP4 录音格式，请切换为文字作答')
      return
    }
    const capture: Capture = { startedAt: 0, size: 0, chunks: [] }
    active.current = capture
    onCapturing(true)
    setState('permission')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      capture.stream = stream
      if (active.current !== capture) {
        release(capture)
        return
      }
      const recorder = new MediaRecorder(stream, { mimeType })
      capture.recorder = recorder
      recorder.addEventListener('dataavailable', ({ data }) => {
        if (active.current !== capture || !data.size) return
        capture.size += data.size
        if (capture.size > MAX_BYTES) {
          finish(capture, '录音超过 20 MiB，请缩短回答后重录')
          return
        }
        capture.chunks.push(data)
      })
      recorder.addEventListener('error', () => finish(capture, '录音中断，请检查麦克风后重录'))
      recorder.addEventListener('stop', () => {
        if (active.current !== capture) return
        const durationMs = Math.min(MAX_DURATION, Math.round((capture.stoppedAt ?? performance.now()) - capture.startedAt))
        const type = recorder.mimeType || mimeType
        const blob = new Blob(capture.chunks, { type })
        if (!blob.size || durationMs <= 0) {
          finish(capture, '未录到可播放的声音，请重新录音')
          return
        }
        onRecorded({ blob, durationMs, filename: type.startsWith('audio/mp4') ? 'answer.m4a' : 'answer.webm',
          uploadKey: crypto.randomUUID() })
        finish(capture)
      })
      capture.startedAt = performance.now()
      recorder.start(250)
      setElapsed(0)
      setState('recording')
      capture.timer = window.setInterval(() => setElapsed(performance.now() - capture.startedAt), 250)
      capture.deadline = window.setTimeout(() => stop(capture), MAX_DURATION)
    } catch (failure) {
      finish(capture, microphoneError(failure))
    }
  }

  return <div className="personal-interview-recorder">
    {state === 'permission' && <p role="status">等待麦克风授权</p>}
    {state === 'recording' && <p role="status">正在录音 · {durationLabel(elapsed)}</p>}
    {state === 'stopping' && <p role="status">正在保存本地录音</p>}
    {state === 'idle' && draft && <div className="personal-interview-playback">
      <p>录音完成 · {durationLabel(draft.durationMs)}</p>
      {url && <audio aria-label="回放本地录音" src={url} controls preload="metadata" />}
    </div>}
    {error && <Alert type="error" showIcon title={error} />}
    <div className="personal-question-actions">
      {state === 'recording' && <Button onClick={() => { if (active.current) stop(active.current) }}>停止录音</Button>}
      {state === 'idle' && <Button disabled={disabled} onClick={() => void record()}>
        {draft ? '重新录音' : '开始录音'}
      </Button>}
    </div>
  </div>
}
