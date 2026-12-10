# ADR-0002 模型统一经 OpenAI 兼容网关和逻辑模型名访问

- 状态：已接受 · 日期：2026-12-10 · 适用范围：全局

## 背景
客户要求私有化部署（vLLM + Qwen3），开发期可能没有 GPU，不同环节对模型的需求不同（工具调用、长文本、低延迟）。

## 决策
- 所有模型通过 `packages/llm.Gateway` 访问，协议为 OpenAI Chat Completions / Embeddings。
- 业务代码只使用逻辑模型名（`chat-main`、`chat-fast`、`embed`、`rerank`），映射在配置中维护。
- Gateway 负责超时、重试、并发限制、token 统计、Langfuse 上报、结构化输出校验。
- 测试使用 `FakeLLM`。

## 后果
- 换模型只改配置，评测回归后上线。
- 不直接使用某家模型的专有特性；确需使用时在 Gateway 加能力开关。
