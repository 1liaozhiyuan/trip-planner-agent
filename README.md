# LangChain 智能旅行助手


## 技术栈

- FastAPI
- Vue 3 + TypeScript + Vite
- LangChain
- `langchain-openai`
- `langchain-mcp-adapters`
- 高德地图 `amap-mcp-server`

## 工作流

1. 通过 LangChain MCP Adapter 并发检索真实景点、天气和酒店。
2. 使用 `ChatOpenAI.with_structured_output(TripPlan)` 生成类型安全的旅行计划。
3. 使用现有 FastAPI 接口返回结果，前端保持兼容。
4. 支持异步任务进度、POI 图片、路线规划和单景点局部替换。

地图数据采用确定性的 MCP 工具调用，不依赖模型拼接工具调用字符串。模型只负责需要推理的行程整合。

## 初始化

```powershell
cd backend
Copy-Item .env.example .env
.\.langchain-trip-agent\Scripts\Activate.ps1
pip install -r requirements.txt
```

编辑 `backend/.env`，填写：

```dotenv
LLM_MODEL_ID=your-model-name
LLM_API_KEY=your-api-key
LLM_BASE_URL=https://api.openai.com/v1
AMAP_API_KEY=your-amap-api-key
```

## 启动

```powershell
cd backend
.\.langchain-trip-agent\Scripts\Activate.ps1
python run.py
```

另开一个终端：

```powershell
cd frontend
npm install
npm run dev
```

访问 `http://localhost:5173`，API 文档位于 `http://localhost:8000/docs`。

## 测试

```powershell
cd backend
.\.langchain-trip-agent\Scripts\python.exe -m unittest discover -s tests -v
```

