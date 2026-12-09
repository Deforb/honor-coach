# HonorCoach

HonorCoach 是一个面向《王者荣耀》录像复盘的 AI 决策分析 MVP。它接收录像和视频播放时间点，抽取时间点之前的多粒度画面，先识别局势，再给出带证据的行动建议。

## 当前能力

- 支持 MP4、MOV、MKV、WebM、FLV 视频上传和服务端解析。
- FLV 预览请求会在后端缓存为 H.264 MP4，避免依赖浏览器原生 FLV 播放能力。
- 不兼容浏览器原生播放的录像会在后台生成预览，页面会显示真实准备状态。
- 支持 `516`、`08:36`、`00:08:36` 三种时间格式。
- 支持快速模式和标准模式。
- 标准模式拆分为视频感知和决策推理两个阶段。
- 支持 OpenAI 兼容多模态接口。
- 内置明确标记为“模拟数据”的 MockProvider，便于离线开发和测试。
- 使用 SQLite 保存视频元数据、分析运行记录和缓存结果。
- 支持 CLI 分析和 Markdown 报告导出。
- 预留知识检索接口，第一版使用 EmptyKnowledgeRetriever。

## 启动

需要 Python 3.12、`uv`、Node.js 18+ 和 npm。

```powershell
cd backend
uv sync
Copy-Item .env.example .env
uv run python -m uvicorn app.main:app --reload
```

另开终端启动前端。

```powershell
cd frontend
npm install
npm run dev
```

访问 `http://localhost:5173`。

## 使用真实模型

在 `.env` 中配置：

```dotenv
HC_PROVIDER=openai_compatible
OPENAI_API_KEY=your-key
OPENAI_BASE_URL=https://api.openai.com/v1
HC_PERCEPTION_MODEL=支持图像输入的感知模型
HC_DECISION_MODEL=支持图像输入的决策模型
```

如果使用其他 OpenAI 兼容服务，只需修改 `OPENAI_BASE_URL` 和模型名。API Key 不写入源代码。

## CLI

```powershell
cd backend
uv run honorcoach analyze `
  --video path\to\match.mp4 `
  --time 08:36 `
  --hero 不知火舞 `
  --lane 中路 `
  --mode standard `
  --report output\analysis.md
```

## 测试和检查

```powershell
cd backend
uv run python -m pytest ../tests
uv run ruff check app ../tests
```

## 项目结构

```text
backend/app/
  api.py          FastAPI 路由
  analysis.py     分析流水线
  database.py     SQLite 持久化
  models.py       结构化数据模型
  providers.py    OpenAI 兼容 Provider 和 MockProvider
  video.py        PyAV 抽帧及区域裁剪
  cli.py          独立命令行入口
frontend/
  src/App.vue     分析工作台
  src/style.css   深色设计系统样式
backend/prompts/
  perception.md   感知 Prompt
  decision.md     决策 Prompt
```

## 约束

系统只读取用户提供的录像和模型返回结果，不控制游戏、不注入进程、不读取游戏内存，也不把目标时间点之后的画面传入分析流程。
