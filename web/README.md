# 审查页前端（CR-25）

Vite + React + TypeScript，生产由 nginx 托管（compose 服务 `contract-review-web`，端口 8180，`/api` 反向代理到 API）。

```bash
cd web
npm ci
npm run dev          # http://localhost:5173，/api 代理到 http://localhost:8101（VITE_API_TARGET 可改）
npm run build        # tsc 类型检查 + 打包到 dist/
npm run lint
npm test             # vitest（纯函数）
npm run gen:api      # 契约变更后重新生成 src/api/schema.d.ts；check:api 校验是否最新
```

页面：登录 → 合同列表（上传后自动创建审查任务、按标题搜索、进行中自动刷新）→ 审查详情（左原文、右意见，点击互相定位；按风险过滤；采纳 / 驳回 / 修改；取消；下载批注版）。清单管理暂用接口（`POST /api/v1/checklists`）。

JWT 存 sessionStorage（关闭标签页即失效）；所有合同文本以 React 文本节点渲染，不使用 innerHTML。
