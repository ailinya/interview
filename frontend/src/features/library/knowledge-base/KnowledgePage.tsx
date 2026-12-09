/** @jsxRuntime classic */
import * as React from 'react'
import {
  App as AntApp,
  Breadcrumb,
  Button,
  Empty,
  Form,
  Input,
  Modal,
  Progress,
  Table,
  Tag,
  Upload,
  type TableColumnsType,
  type UploadProps,
} from 'antd'
import { useState } from 'react'
import { Icon } from '../../../components/Icon'
import { Status } from '../../../components/Status'
import { KnowledgeTree } from '../../../components/KnowledgeTree'
import { useKnowledgeItems } from '../../../hooks/useKnowledgeItems'
import { initialKnowledge } from './initialKnowledge'
import type { KnowledgeFile, KnowledgeItem } from './types'
import { getDocumentFileInfo, isSupportedFile, supportedFiles } from '../../../utils/documentFile'

function toLocalFile(file: File, parentId: string): KnowledgeFile {
  const { format, size } = getDocumentFileInfo(file)
  return {
    id: crypto.randomUUID(),
    parentId,
    name: file.name,
    kind: 'file',
    format,
    source: '本地添加',
    updated: '刚刚',
    status: 'local',
    size,
  }
}

export function KnowledgePage({ onQa }: { onQa: () => void }) {
  const [items, setItems] = useKnowledgeItems()
  const [selectedId, setSelectedId] = useState('ai')
  const [expandedIds, setExpandedIds] = useState(['ai', 'models', 'rag'])
  const [query, setQuery] = useState('')
  const [dialog, setDialog] = useState<'folder' | 'library' | null>(null)
  const { message } = AntApp.useApp()

  const selected =
    items.find((item) => item.id === selectedId) ?? initialKnowledge[0]
  const directoryId = selected.kind === 'file' ? selected.parentId : selected.id
  const children =
    selected.kind === 'file'
      ? [selected]
      : items.filter((item) => item.parentId === selected.id)
  const entries = children.filter((item) =>
    item.name.toLowerCase().includes(query.trim().toLowerCase()),
  )

  function selectItem(id: string) {
    setSelectedId(id)
    setQuery('')
  }

  function expand(id: string) {
    setExpandedIds((current) =>
      current.includes(id) ? current : [...current, id],
    )
  }

  function createDirectory({ name: value }: { name: string }) {
    if (!dialog) return
    const name = value.trim()

    const parentId = dialog === 'library' ? null : directoryId
    if (
      items.some((item) => item.parentId === parentId && item.name === name)
    ) {
      void message.warning('当前目录已存在同名项目')
      return
    }

    const id = crypto.randomUUID()
    setItems((current) => [
      ...current,
      { id, parentId, name, kind: dialog, updated: '刚刚' },
    ])
    if (parentId) expand(parentId)
    expand(id)
    selectItem(id)
    setDialog(null)
    void message.success('创建成功')
  }

  function addFiles(files: File[]) {
    const accepted = files.filter(isSupportedFile)
    if (!accepted.length) {
      void message.warning('请选择受支持的文件格式')
      return
    }
    const newItems = accepted.map((file) => toLocalFile(file, directoryId))
    setItems((current) => [...current, ...newItems])
    expand(directoryId)
    selectItem(directoryId)
    void message.success(`已添加 ${newItems.length} 个本地文件记录`)
  }

  const uploadProps: UploadProps = {
    accept: { format: supportedFiles, filter: () => true },
    multiple: true,
    showUploadList: false,
    beforeUpload(file, batch) {
      if (file === batch[0]) addFiles(batch)
      return Upload.LIST_IGNORE
    },
  }

  const columns: TableColumnsType<KnowledgeItem> = [
    {
      title: '名称',
      key: 'name',
      width: '39%',
      render: (_, item) => {
        const file = item.kind === 'file' ? item : null
        const video = file?.format === '视频'
        const icon = file ? (video ? 'video' : 'file') : 'folder'
        const size = file
          ? file.size ?? '—'
          : `${items.filter((candidate) => candidate.parentId === item.id).length} 个项目`

        return (
          <Button
            type="text"
            className="file-name"
            icon={
              <span className={`file-icon ${video ? 'is-video' : file ? '' : 'is-folder'}`}>
                <Icon name={icon} size={19} />
              </span>
            }
            onClick={() => {
              selectItem(item.id)
              if (!file) expand(item.id)
            }}
          >
            <span className="file-label">
              <strong>{item.name}</strong>
              <small>{size}</small>
            </span>
          </Button>
        )
      },
    },
    {
      title: '类型',
      key: 'format',
      width: '11%',
      render: (_, item) => item.kind === 'file' ? item.format : '文件夹',
    },
    {
      title: '来源',
      key: 'source',
      width: '13%',
      render: (_, item) => item.kind === 'file' ? item.source : '—',
    },
    {
      title: '更新时间',
      dataIndex: 'updated',
      width: '15%',
      render: (updated) => updated ?? '—',
    },
    {
      title: '处理状态',
      key: 'status',
      render: (_, item) => {
        if (item.kind !== 'file') return '—'
        switch (item.status) {
          case 'ready':
            return <Status type="ready">可用</Status>
          case 'processing':
            return (
              <div className="index-status">
                <Status type="processing">建立索引 72%</Status>
                <Progress percent={72} showInfo={false} size="small" />
              </div>
            )
          case 'local':
            return <Status type="waiting">本地记录</Status>
          default:
            return '—'
        }
      },
    },
    {
      key: 'actions',
      width: 48,
      render: (_, item) => (
        <Button
          aria-label={`${item.name}的更多操作`}
          type="text"
          size="small"
          icon={<Icon name="more" size={17} />}
          disabled
        />
      ),
    },
  ]

  return (
    <div className="knowledge-layout">
      <aside className="tree-panel" aria-label="知识库目录">
        <div className="tree-head">
          <div>
            <span className="eyebrow">工作空间</span>
            <h2>知识库</h2>
          </div>
          <Button
            aria-label="新建知识库"
            icon={<Icon name="plus" size={17} />}
            onClick={() => setDialog('library')}
          />
        </div>
        <div className="tree-list">
          <KnowledgeTree
            items={items}
            selectedId={selected.id}
            expandedIds={expandedIds}
            onSelect={selectItem}
            onExpand={setExpandedIds}
          />
        </div>
        <div className="storage-card">
          <div className="storage-top">
            <span>空间用量</span>
            <b>6.8 / 20 GB</b>
          </div>
          <Progress percent={34} showInfo={false} size="small" />
          <p>包含 32 份资料与 4 个视频</p>
        </div>
      </aside>
      <main className="content-panel">
        <div className="content-head">
          <div>
            <Breadcrumb
              className="breadcrumb"
              items={[{ title: '知识库' }, { title: selected.name }]}
            />
            <div className="title-line">
              <h1>{selected.name}</h1>
              <Tag variant="filled">{children.length} 项</Tag>
            </div>
            <p>集中管理资料，完成解析后即可用于问答和模拟面试。</p>
          </div>
          <div className="head-actions">
            <Button icon={<Icon name="folder" size={17} />} onClick={() => setDialog('folder')}>
              新建文件夹
            </Button>
            <Upload {...uploadProps}>
              <Button type="primary" icon={<Icon name="upload" size={17} />}>
                上传文件
              </Button>
            </Upload>
          </div>
        </div>
        {selected.id === 'ai' && (
          <div className="info-strip">
            <div className="info-icon">
              <Icon name="spark" size={18} />
            </div>
            <div>
              <strong>这个知识库已准备好</strong>
              <span>4 份资料可用于检索，1 个视频正在建立索引</span>
            </div>
            <Button className="info-action" type="link" onClick={onQa}>
              前往智能问答 <Icon name="arrow" size={15} />
            </Button>
          </div>
        )}
        <div
          className="table-card"
          style={selected.id === 'ai' ? undefined : { marginTop: 22 }}
        >
          <div className="table-tools">
            <Input
              className="search-box"
              prefix={<Icon name="search" size={17} />}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="搜索当前目录"
              aria-label="搜索当前目录"
              allowClear
            />
            <div className="tool-right">
              <span>按更新时间排序</span>
              <Button size="small" aria-label="筛选" icon={<Icon name="filter" size={16} />} disabled />
              <Button
                size="small"
                aria-label="更多目录操作"
                icon={<Icon name="more" size={17} />}
                disabled
              />
            </div>
          </div>
          <Table
            className="file-table"
            rowKey="id"
            columns={columns}
            dataSource={entries}
            pagination={false}
            size="middle"
            scroll={{ x: 650 }}
            locale={{
              emptyText: (
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={query.trim() ? '未找到匹配的资料' : '当前目录为空，可以添加文件或新建文件夹'}
                />
              ),
            }}
          />
          <Upload.Dragger {...uploadProps} className="file-drop">
            <div className="drop-hint">
              <Icon name="upload" size={16} />
              拖拽文件到这里上传至当前目录
              <span>支持 PDF、Office、Markdown、TXT 与视频</span>
            </div>
          </Upload.Dragger>
        </div>
      </main>
      <Modal
        centered
        destroyOnHidden
        open={dialog !== null}
        title={dialog === 'library' ? '新建知识库' : '新建文件夹'}
        onCancel={() => setDialog(null)}
        okText="创建"
        okButtonProps={{ htmlType: 'submit', form: 'directory-form' }}
      >
        <p className="directory-description">
          {dialog === 'library'
            ? '创建一个独立空间来组织相关资料。'
            : `文件夹将创建在「${items.find((item) => item.id === directoryId)?.name}」中。`}
        </p>
        <Form id="directory-form" layout="vertical" onFinish={createDirectory}>
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, whitespace: true, message: '请输入名称' }]}
          >
            <Input
              autoFocus
              maxLength={100}
              placeholder={dialog === 'library' ? '例如：机器学习笔记' : '请输入文件夹名称'}
            />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
