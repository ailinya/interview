import { Avatar, Badge, Button, Dropdown, Menu, Popover, Progress } from 'antd'
import { useState, type ReactNode } from 'react'
import { Icon } from '../../components/Icon'
import { modules, type ModuleKey, type PageKey } from './navigation'
import type { User } from '../../features/auth/authApi'

type WorkspaceLayoutProps = {
  module: ModuleKey
  page: PageKey
  onModuleChange?: (module: ModuleKey) => void
  onPageChange?: (page: PageKey) => void
  onExitDemo?: () => void
  account?: { user: User; onLogout: () => Promise<void>; signingOut: boolean }
  documentTasks?: ReactNode
  children: ReactNode
}

export function WorkspaceLayout({
  module,
  page,
  onModuleChange,
  onPageChange,
  onExitDemo,
  account,
  documentTasks,
  children,
}: WorkspaceLayoutProps) {
  const [taskOpen, setTaskOpen] = useState(false)
  const current = modules.find((item) => item.key === module) ?? modules[0]
  const taskContent = (
    <div className="task-popover">
      <div className="popover-head">
        <b>上传任务</b>
        <Button type="link" size="small" onClick={() => setTaskOpen(false)}>收起</Button>
      </div>
      <div className="task-entry">
        <div className="file-icon is-video">
          <Icon name="video" size={17} />
        </div>
        <div>
          <strong>LangGraph 入门视频.mp4</strong>
          <span>建立索引 · 72%</span>
          <Progress percent={72} showInfo={false} size="small" />
        </div>
      </div>
      <div className="task-entry done">
        <div className="file-icon">
          <Icon name="file" size={17} />
        </div>
        <div>
          <strong>智能体工程实践.pdf</strong>
          <span>处理完成 · 今天 09:04</span>
        </div>
        <Icon name="check" size={16} />
      </div>
      <Button
        type="link" block
        onClick={() => {
          onModuleChange?.('library')
          setTaskOpen(false)
        }}
      >
        查看全部任务 <Icon name="arrow" size={14} />
      </Button>
    </div>
  )
  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/workspace" aria-label="知屿工作空间">
          <div className="brand-mark">
            <Icon name="logo" size={21} />
          </div>
          <span>知屿</span>
        </a>
        <Menu
          aria-label="业务模块"
          className="topnav"
          mode="horizontal"
          items={modules.map(({ key, label }) => ({ key, label, disabled: !!account && key === 'interview' }))}
          selectedKeys={[module]}
          onClick={({ key }) => onModuleChange?.(key as ModuleKey)}
        />
        <div className="top-actions">
          {documentTasks}
          {!account && <Popover
            content={taskContent}
            placement="bottomRight"
            trigger="click"
            open={taskOpen}
            onOpenChange={setTaskOpen}
          >
            <div className="task-actions">
              <Button icon={<Icon name="task" size={17} />} aria-expanded={taskOpen}>
                上传任务 <Badge count={1} size="small" />
              </Button>
              <Button
                aria-label="查看任务通知"
                aria-expanded={taskOpen}
                icon={<Icon name="bell" size={18} />}
              />
            </div>
          </Popover>}
          {account ? (
            <Dropdown
              trigger={['click']}
              menu={{ items: [{
                key: 'logout',
                label: '退出登录',
                disabled: account.signingOut,
                onClick: () => void account.onLogout(),
              }] }}
            >
              <button className="account-chip account-button" type="button" aria-label="账号菜单" aria-haspopup="menu">
                <Avatar className="avatar" size={32} src={account.user.avatarUrl || undefined} aria-hidden="true">
                  {[...(account.user.displayName.trim() || account.user.username)][0]}
                </Avatar>
                <span className="account-identity">
                  <strong title={account.user.displayName}>{account.user.displayName}</strong>
                  <span title={account.user.username}>@{account.user.username}</span>
                </span>
                <Icon name="down" size={14} />
              </button>
            </Dropdown>
          ) : <div className="account-chip">
            <Avatar className="avatar" size={34} aria-hidden="true">
              知
            </Avatar>
            <div>
              <strong>知屿访客</strong>
              <span>演示工作台</span>
            </div>
          </div>}
          {!account && onExitDemo && <Button type="link" onClick={onExitDemo}>返回登录</Button>}
        </div>
      </header>
      <div className="body-shell">
        <aside className="module-sidebar">
          <div className="module-title">
            <span>{current.label}</span>
          </div>
          <Menu
            aria-label={current.label}
            className="module-menu"
            mode="inline"
            theme="dark"
            selectedKeys={[page]}
            items={current.pages.map(({ key, icon, label }) => ({
              key,
              icon: <Icon name={icon} size={18} />,
              label,
              disabled: !!account && (key === 'questions' || key === 'records'),
            }))}
            onClick={({ key }) => onPageChange?.(key as PageKey)}
          />
          <div className="side-bottom">
            <Button type="text" disabled>
              <Icon name="settings" size={17} />
              设置
            </Button>
            <Button type="text" disabled>
              <Icon name="user" size={17} />
              个人空间
            </Button>
          </div>
        </aside>
        <div className="workspace">{children}</div>
      </div>
    </div>
  )
}
