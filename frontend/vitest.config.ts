import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    css: { include: [/tokens\.css/] }, // tokens.test.ts reads it
    include: ['src/**/*.test.{ts,tsx}'],
  },
});
