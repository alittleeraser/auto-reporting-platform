import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    // Element Plus 全量运行时单独缓存在 vendor-element；其 gzip 约 311 KB，主业务入口保持十余 KB。
    chunkSizeWarningLimit: 1000,
    rollupOptions: {
      output: {
        manualChunks(id: string) {
          if (id.includes('node_modules/element-plus') || id.includes('node_modules/@element-plus')) return 'vendor-element'
          if (/node_modules\/(@vue|vue|vue-router)\//.test(id)) return 'vendor-vue'
          return undefined
        },
      },
    },
  },
})
