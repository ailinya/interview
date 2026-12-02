import { Button, Progress, Spin } from 'antd'
import { useEffect, useState } from 'react'
import { Icon } from '../../../components/Icon'

export default function InterviewSession({ onExit }: { onExit: () => void }) {
  const questions = [
    '请解释 RAG 系统中混合检索的工作原理，以及它相比单一向量检索的优势。',
    '在生产环境中，你会如何设计文档切分策略？请说明需要权衡的因素。',
    '如果 RAG 系统的召回结果相关，但最终回答仍不准确，你会如何排查？',
    '请介绍 reranker 在检索链路中的作用，以及如何评估它的效果。',
    '如何为一个企业级 RAG 应用建立持续评估与优化机制？',
  ]
  const [current, setCurrent] = useState(0)
  const [recordState, setRecordState] = useState<
    'idle' | 'recording' | 'ready' | 'submitted'
  >('idle')
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    if (recordState !== 'recording') return
    const interval = window.setInterval(
      () => setSeconds((value) => value + 1),
      1000,
    )
    return () => window.clearInterval(interval)
  }, [recordState])

  const startRecording = () => {
    setSeconds(0)
    setRecordState('recording')
  }
  const stopRecording = () => setRecordState('ready')
  const submit = () => setRecordState('submitted')
  const next = () => {
    if (current === questions.length - 1) {
      onExit()
      return
    }
    setCurrent((index) => index + 1)
    setRecordState('idle')
    setSeconds(0)
  }
  const time = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`
  return (
    <div className="interview-page">
      <header className="interview-top">
        <Button type="text" className="exit-interview" onClick={onExit}>
          <span aria-hidden="true">×</span>
          退出面试
        </Button>
        <div>
          <strong>RAG 系统设计专项面试</strong>
          <span>AI 学习资料 · 进阶</span>
        </div>
        <Button className="finish-interview" onClick={onExit}>
          提前交卷
        </Button>
      </header>
      <div className="interview-progress">
        <div className="progress-labels">
          <span>面试进度</span>
          <b>
            {current + 1} / {questions.length}
          </b>
        </div>
        <Progress
          aria-label="面试进度"
          percent={(current + 1) / questions.length * 100}
          steps={questions.length}
          showInfo={false}
        />
      </div>
      <main className="interview-stage">
        <section className="question-card">
          <div className="question-label">
            <span>主问题 {current + 1}</span>
            <small>建议回答 3–5 分钟</small>
          </div>
          <h1>{questions[current]}</h1>
          <div className="focus-point">
            <Icon name="spark" size={16} />
            <div>
              <b>考查重点</b>
              <p>检索策略理解、技术选型依据与实际工程经验</p>
            </div>
          </div>
          <Button type="link" className="source-reference">
            <Icon name="file" size={15} />
            参考资料：智能体工程实践.pdf · 第 18–22 页
            <Icon name="chevron" size={13} />
          </Button>
        </section>
        <section className={`recording-card ${recordState}`}>
          <div className="recording-status">
            {recordState === 'idle' && '准备好后开始录音'}
            {recordState === 'recording' && '正在录音'}
            {recordState === 'ready' && '录音已完成'}
            {recordState === 'submitted' && '回答已提交，正在转写'}
          </div>
          <div className="waveform">
            {Array.from({ length: 35 }).map((_, i) => (
              <i
                key={i}
                style={{
                  height:
                    recordState === 'recording'
                      ? `${10 + ((i * 13) % 32)}px`
                      : '8px',
                }}
              />
            ))}
          </div>
          <div className="record-time">
            {recordState === 'idle' ? '00:00' : time}
          </div>
          {recordState === 'idle' && (
            <Button type="text" className="record-main" onClick={startRecording}>
              <span>
                <Icon name="mic" size={25} />
              </span>
              开始录音
            </Button>
          )}
          {recordState === 'recording' && (
            <Button type="text" danger className="record-main stop" onClick={stopRecording}>
              <span>
                <Icon name="stop" size={22} />
              </span>
              停止录音
            </Button>
          )}
          {recordState === 'ready' && (
            <div className="record-ready-actions">
              <Button>
                <Icon name="play" size={15} />
                回放
              </Button>
              <Button onClick={startRecording}>
                <Icon name="mic" size={15} />
                重录
              </Button>
              <Button type="primary" onClick={submit}>
                <Icon name="upload" size={15} />
                提交回答
              </Button>
            </div>
          )}
          {recordState === 'submitted' && (
            <div className="transcribing">
              <Spin size="small" />
              <div>
                <b>录音上传成功</b>
                <small>正在转写，你也可以继续下一题</small>
              </div>
            </div>
          )}
          <p className="mic-tip">
            录音仅用于本次面试分析，请确保麦克风可正常使用。
          </p>
        </section>
      </main>
      <footer className="interview-footer">
        <Button
          disabled={current === 0}
          onClick={() => {
            setCurrent((c) => Math.max(0, c - 1))
            setRecordState('idle')
          }}
        >
          上一题
        </Button>
        <span>
          {recordState === 'submitted' ? '回答已保存' : '提交回答后可继续'}
        </span>
        <Button
          type="primary"
          disabled={recordState !== 'submitted'}
          onClick={next}
        >
          {current === questions.length - 1 ? '完成面试' : '下一题'}
          <Icon name="arrow" size={15} />
        </Button>
      </footer>
    </div>
  )
}
