import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  base: './',
  publicDir: false,
  build: {
    outDir: '../soundstage/web',
    emptyOutDir: true,
    license: { fileName: 'third-party-licenses.txt' },
  },
})
