import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// 开发时把 /api 代理到本机 API（make up PROFILE=app 后端口 8101）；生产由 nginx 反向代理。
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": process.env.VITE_API_TARGET ?? "http://localhost:8101" },
  },
  test: { environment: "node" },
});
