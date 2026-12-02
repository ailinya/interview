import { Alert, Form, Input, Modal } from 'antd'
import { useState } from 'react'
import { applyFieldErrors, describeApiError } from '../../../services/apiClient'
import type { DirectoryNode } from './usePersonalKnowledge'

export type DirectoryAction =
  | { type: 'create-library' }
  | { type: 'create-folder'; parent: DirectoryNode }
  | { type: 'edit' | 'delete'; node: DirectoryNode; parent?: DirectoryNode }

export type DirectoryFields = { name: string; description?: string }

function actionTitle(action: DirectoryAction) {
  switch (action.type) {
    case 'create-library': return '新建知识库'
    case 'create-folder': return '新建文件夹'
    case 'delete': return action.node.kind === 'library' ? '删除知识库' : '删除文件夹'
    case 'edit': return action.node.kind === 'library' ? '编辑知识库' : '重命名文件夹'
  }
}

export function DirectoryDialog({ action, onSubmit, onCancel }: {
  action: DirectoryAction
  onSubmit: (fields: DirectoryFields) => Promise<void>
  onCancel: () => void
}) {
  const [form] = Form.useForm<DirectoryFields>()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const isDelete = action.type === 'delete'
  const hasDescription = action.type === 'create-library' || action.type === 'edit' && action.node.kind === 'library'
  const title = actionTitle(action)

  async function submit(fields: DirectoryFields) {
    setSaving(true)
    setError('')
    try {
      await onSubmit(fields)
    } catch (failure) {
      const errors = applyFieldErrors(failure, hasDescription ? ['name', 'description'] as const : ['name'] as const)
      if (errors.length) form.setFields(errors)
      else setError(describeApiError(failure))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open
      title={title}
      okText={isDelete ? '确认删除' : '保存'}
      cancelText="取消"
      onCancel={saving ? undefined : onCancel}
      cancelButtonProps={{ disabled: saving }}
      keyboard={!saving}
      closable={!saving}
      mask={{ closable: !saving }}
      okButtonProps={{ danger: isDelete, loading: saving }}
      onOk={() => {
        if (isDelete) void submit({ name: action.node.name })
        else form.submit()
      }}
    >
      {error && <Alert className="directory-alert" type="error" showIcon title={error} />}
      {isDelete ? (
        <p>确认删除「{action.node.name}」？此操作无法撤销，仅可删除空目录。</p>
      ) : (
        <Form
          form={form}
          layout="vertical"
          disabled={saving}
          onFinish={submit}
          initialValues={action.type === 'edit'
            ? { name: action.node.name, description: action.node.kind === 'library' ? action.node.description : undefined }
            : undefined}
        >
          <Form.Item name="name" label="名称" rules={[{ required: true, whitespace: true, message: '请输入名称' }]}>
            <Input autoFocus maxLength={120} />
          </Form.Item>
          {hasDescription && <Form.Item name="description" label="描述">
            <Input.TextArea rows={3} maxLength={2000} />
          </Form.Item>}
        </Form>
      )}
    </Modal>
  )
}
