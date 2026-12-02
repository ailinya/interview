import { Alert, Button, Card, Form, Input, Spin } from 'antd'
import { useState } from 'react'
import { Icon } from '../../components/Icon'
import { applyFieldErrors, describeApiError } from '../../services/apiClient'
import { authApi, type Credentials } from './authApi'
import './auth.css'

type AuthFields = Credentials & { displayName?: string }

export function SessionStatus({ error, retry }: { error?: string; retry: () => void }) {
  return (
    <main className="auth-shell">
      <Card className="auth-card">
        {error ? (
          <>
            <Alert type="error" showIcon title={error} />
            <Button type="primary" onClick={retry}>重试恢复会话</Button>
          </>
        ) : (
          <div className="auth-loading" role="status">
            <Spin />正在确认账号会话
          </div>
        )}
      </Card>
    </main>
  )
}

export function AuthPage({ onLogin, onDemo, notice }: {
  onLogin: (credentials: Credentials) => Promise<void>
  onDemo: () => void
  notice?: string
}) {
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [registered, setRegistered] = useState(false)
  const [form] = Form.useForm<AuthFields>()
  const registering = mode === 'register'

  function changeMode(nextMode: typeof mode) {
    setMode(nextMode)
    setError('')
    setRegistered(false)
    form.setFields([{ name: 'username', errors: [] }, { name: 'password', errors: [], value: '' }])
  }

  async function submit({ username, password, displayName }: AuthFields) {
    setError('')
    setPending(true)
    try {
      const credentials = { username: username.trim(), password }
      if (registering) {
        const name = displayName?.trim()
        await authApi.register({ ...credentials, ...(name ? { displayName: name } : {}) })
        changeMode('login')
        setRegistered(true)
      } else {
        await onLogin(credentials)
      }
    } catch (failure) {
      const fieldErrors = applyFieldErrors(failure, ['username', 'password', 'displayName'] as const)
      if (fieldErrors.length) form.setFields(fieldErrors)
      else setError(describeApiError(failure))
    } finally {
      setPending(false)
    }
  }

  return (
    <main className="auth-shell">
      <Card className="auth-card">
        <div className="auth-brand">
          <span className="brand-mark"><Icon name="logo" size={22} /></span>
          <span>知屿</span>
        </div>
        <h1>{registering ? '注册账号' : '登录知屿'}</h1>
        {error ? <Alert type="error" showIcon title={error} /> :
          registered ? <Alert type="success" showIcon title="注册成功，请登录" /> :
          notice ? <Alert type="info" showIcon title={notice} /> : null}
        <Form form={form} layout="vertical" onFinish={submit} disabled={pending}>
          <Form.Item
            name="username"
            label="用户名"
            normalize={(value: string) => value.trim()}
            rules={[
              { required: true, message: '请输入用户名' },
              ...(registering ? [{ pattern: /^[A-Za-z0-9_.-]{3,64}$/, message: '使用 3–64 位英文字母、数字、下划线、点或连字符' }] : []),
            ]}
          >
            <Input autoComplete="username" maxLength={64} autoFocus />
          </Form.Item>
          {registering && (
            <Form.Item name="displayName" label="显示名称（选填）">
              <Input autoComplete="nickname" maxLength={120} />
            </Form.Item>
          )}
          <Form.Item
            name="password"
            label="密码"
            rules={[
              { required: true, message: '请输入密码' },
              ...(registering ? [{ min: 8, message: '密码至少需要 8 个字符' }] : []),
            ]}
          >
            <Input.Password autoComplete={registering ? 'new-password' : 'current-password'} maxLength={256} />
          </Form.Item>
          <Button block type="primary" htmlType="submit" loading={pending}>
            {registering ? '注册' : '登录'}
          </Button>
        </Form>
        <div className="auth-actions">
          <Button type="link" disabled={pending} onClick={() => changeMode(registering ? 'login' : 'register')}>
            {registering ? '返回登录' : '注册账号'}
          </Button>
          <Button type="link" disabled={pending} onClick={onDemo}>浏览演示工作台</Button>
        </div>
      </Card>
    </main>
  )
}
