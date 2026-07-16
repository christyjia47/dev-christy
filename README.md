# Agentic Interview Assistant 访谈助手

面向咨询顾问的"实时访谈副驾"Web 应用：访谈前 AI 生成问题大纲，访谈中实时转录、把回答自动归档到对应问题、追踪必答题覆盖并推荐下一题，访谈后一键生成可追溯的结构化总结。

实现依据：[Agentic Interview Assistant — BRD（MVP）.md](./Agentic%20Interview%20Assistant%20—%20BRD（MVP）.md)

## 功能

**访谈前**
- 项目 / 访谈的创建、编辑、删除（客户信息、受访者信息、访谈目标、预计时长、语言、补充背景）
- AI 生成问题大纲（多分区、多问题）；支持在线编辑、排序、增删、标记必答、设置优先级 P1~P3
- 大纲导出 Markdown 离线编辑，支持上传 Markdown / DOCX / XLSX 并解析为结构化问题（列表项后标 `[必答]` `[P1]`~`[P3]`）

**访谈中（工作台）**
- **单机模式（主模式）**：顾问电脑一支麦克风收录双方对话，音频流送后端，讯飞实时语音转写大模型（RTASR LLM）做转录 + 说话人盲分；讲话人的顾问/受访者角色由映射 LLM 从语义判定（谁在提问、谁在回答），点击转录中的说话人标签可手动纠正
- 双设备模式（降级备用）：`config.json` 中 `asr.provider` 设为 `webspeech` 时，退回浏览器 Web Speech 识别，受访者通过"加入链接"用自己的设备开麦
- 原始录音自动保存，访谈后可下载 WAV（`/api/interviews/{id}/recording.wav`）
- LLM 实时把受访者回答映射到大纲问题下，增量合并答案要点，标记"已回答 / 回答不足"
- 自动识别大纲外的有效新话题，生成"新增问题"并标记
- 每条 AI 归档的答案都挂有证据发言（可点开查看原始发言 U 编号）
- AI 副驾面板：剩余时间倒计时、已覆盖问题数、必答题回答进度、新增问题数、**建议下一题及理由**（确定性打分：必答未覆盖 > 剩余时间 > 优先级 > 话题连续性，符合 BRD 7.1）
- 一键标记已充分回答 / 跳过、手工添加问题、手工笔记、暂停 / 结束访谈
- 底栏：麦克风开关与电平、音频输入/输出设备选择、房间连接与录制状态

**访谈后**
- 一键生成访谈总结：背景与目标、执行摘要、关键发现、必答覆盖情况、待跟进问题、风险与假设、行动建议、按问题归档的答案（含证据编号）、完整转录（含时间戳）
- 总结在线编辑、导出 Markdown

## 技术架构

```
浏览器（React + Vite + TS）
 ├─ AudioWorklet 采集麦克风 → 16k/16bit PCM 帧 → WebSocket 流送后端
 └─ 控制 WebSocket ⇅（转录、状态、推荐、角色纠正）
FastAPI 后端（Python）
 ├─ ASR provider 抽象
 │   ├─ iflytek：讯飞实时语音转写大模型（转录 + 说话人盲分），主模式
 │   └─ webspeech：浏览器端识别，双设备降级模式
 ├─ 句子聚合器（子句级 final → 完整句子；按说话人切换/句末标点/超时聚合）
 ├─ 实时映射引擎（去抖 2s，增量发送「压缩大纲状态 + 最近对话窗口」给 LLM）
 │   └─ 同一次调用完成：说话人角色语义判定 + 答案归档 + 覆盖判定 + 新话题识别
 ├─ 下一题推荐（确定性评分 + LLM 话题信号）
 ├─ LLM 适配器：Anthropic / 任意 OpenAI 兼容 API / Mock（离线可跑）
 ├─ 录音落盘（data/recordings/*.wav，供回放与事后重处理）
 └─ SQLite 存储（data/interview_assistant.db，自动创建）
```

## Setup（Windows 11，本地运行）

前置要求：Python 3.10+、Node.js 18+、Chrome 或 Edge 浏览器（Web Speech API 需要）。

```powershell
# 1. 安装后端依赖
cd backend
python -m pip install -r requirements.txt

# 2. 构建前端（一次性；改前端代码后需重新 build）
cd ..\frontend
npm install
npm run build

# 3. 启动（或直接双击根目录 start.bat）
cd ..\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 **http://127.0.0.1:8000** 即可使用。

### 前端开发模式（可选，改前端代码热更新）

```powershell
cd frontend
npm run dev     # 访问 http://localhost:5173，API/WS 自动代理到 8000
```

## LLM 配置（config.json）

默认 `provider: "mock"`：**不需要任何 API key 即可端到端演示**（大纲生成、实时归档、总结均由内置规则模拟）。接入真实 LLM 效果更好，编辑根目录 `config.json`：

**Anthropic Claude（推荐）**
```json
"llm": {
  "provider": "anthropic",
  "api_key": "sk-ant-...",
  "model": "claude-sonnet-5",
  "fast_model": "claude-haiku-4-5-20251001"
}
```

**任意 OpenAI 兼容接口**（OpenAI / DeepSeek / Moonshot / 通义等）
```json
"llm": {
  "provider": "openai",
  "base_url": "https://api.deepseek.com/v1",
  "api_key": "sk-...",
  "model": "deepseek-chat"
}
```

**本地模型（利用你的双 RTX 5060Ti，如 Ollama / vLLM / LM Studio）**
```json
"llm": {
  "provider": "openai",
  "base_url": "http://127.0.0.1:11434/v1",
  "api_key": "",
  "model": "qwen3:32b"
}
```

- `model` 用于大纲生成和访谈总结（重质量）；`fast_model` 用于访谈中的实时映射（重延迟），不填则用 `model`。
- 也可用环境变量覆盖：`LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`。
- 改完配置重启后端生效；页面右上角会显示当前模式。

## Demo 演练流程（约 5 分钟）

1. **访谈前**：创建项目（填客户与背景）→ 创建访谈（填受访者、目标、45 分钟）→ 点「AI 生成大纲」→ 调整问题、勾选必答、设置优先级 → 也可演示"导出 Markdown → 修改 → 上传"
2. **访谈中**：点「开始访谈」进工作台 → 开启麦克风授权 → 两人（或一人分饰两角，变化语气）直接对着麦对话 → 观察：转录实时上屏并自动区分说话人、角色被 AI 判定为顾问/受访者（可点击纠正）、回答自动归档到问题下并显示证据、统计与倒计时刷新、AI 建议下一题及理由 → 聊一个大纲外话题演示"新增问题" → 一键标记已回答/跳过、记笔记
3. **访谈后**：结束访谈 → 自动跳到总结页 → 点「生成访谈总结」→ 演示编辑与导出 Markdown、按问题查看证据发言

## ASR 配置（config.json 的 asr 段）

```json
"asr": {
  "provider": "iflytek",
  "url": "wss://office-api-ast-dx.iflyaisol.com/ast/communicate/v1",
  "app_id": "讯飞控制台 APPID",
  "access_key_id": "讯飞控制台 APIKey",
  "access_key_secret": "讯飞控制台 APISecret",
  "lang": "autodialect",
  "role_type": 2
}
```

- `provider: "iflytek"`：单机模式（主模式），一支麦收双方，服务端转写 + 说话人盲分
- `provider: "webspeech"`：双设备降级模式（浏览器识别，无说话人分离）

## 注意事项

- **单机模式（iflytek）**：只需顾问电脑一支麦克风；说话人区分 = 讯飞盲分切分 + LLM 语义判角色，识别出的角色可在转录里点标签手动纠正。会议室场景建议配一支 USB 全向会议麦，收音质量对转写和分人影响很大。
- **说话人盲分的局限**：两人音色接近或频繁抢话时可能分不开；此时归档仍以语义为准（回答内容照常入档），但角色标签可能需要手动纠正。
- **降级模式（webspeech）**：需 Chrome/Edge 且在 `localhost` 或 HTTPS 下可用；跨机器需 HTTPS（`ngrok`/`caddy`）。
- 数据存在 `data/`（SQLite + 录音），删除该目录即可重置。
- Mock LLM 模式下归档基于关键词匹配，仅作无网络兜底；正式 Demo 用真实 LLM。
