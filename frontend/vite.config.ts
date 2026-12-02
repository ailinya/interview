import react from '@vitejs/plugin-react'
import { codeInspectorPlugin } from 'code-inspector-plugin'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ command, isPreview, mode }) => {
  const env = loadEnv(mode, '.', 'VITE_')
  const proxy = {
    '/api/v1': {
      target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
      changeOrigin: false,
    },
  }
  const plugins = [
    command === 'serve' && !isPreview && codeInspectorPlugin({
      bundler: 'vite',
      editor: 'code',
      // Open the source file in VS Code without reopening a workspace folder.
      pathFormat: ['--reuse-window', '--goto', '{file}:{line}:{column}'],
    }),
    react(),
  ]
  return { plugins, server: { proxy }, preview: { proxy } }
})
