import { App as AntApp, ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './app/App'
import 'antd/dist/reset.css'
import './app/base.css'
import './app/workspace/workspace.css'
import './features/library/knowledge-base/knowledge.css'
import './features/library/knowledge-chat/qa.css'
import './features/collection/collection.css'
import './features/interview/interview.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ConfigProvider
      locale={zhCN}
      button={{ autoInsertSpace: false }}
      theme={{
        token: {
          colorPrimary: '#087f78',
          colorText: '#17242f',
          colorBorder: '#dce5e7',
          borderRadius: 8,
          controlHeight: 36,
          fontFamily: "'Noto Sans SC', 'Microsoft YaHei', system-ui, sans-serif",
        },
        components: {
          Menu: {
            darkItemBg: '#17303b',
            darkItemSelectedBg: '#254650',
            darkItemHoverBg: '#254650',
          },
          Tree: {
            nodeSelectedBg: '#e3f2ef',
            nodeSelectedColor: '#116e68',
            titleHeight: 32,
          },
        },
      }}
    >
      <AntApp>
        <App />
      </AntApp>
    </ConfigProvider>
  </StrictMode>,
)
