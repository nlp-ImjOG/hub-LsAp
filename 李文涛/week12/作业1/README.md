# 楼道消防安全多模态识别

手机/桌面网页上传一张楼道照片，后端通过 DeepSeek 视觉模型识别消防风险。项目分为 Agent、Workflow、API、静态前端和应用入口。

## 目录结构

```text
作业1/
├─ app/
│  ├─ agents/                 # 视觉 Agent、角色规则、模型调用与结果约束
│  ├─ api/                    # HTTP 路由
│  ├─ workflows/              # 图片校验、预处理、Agent 编排
│  ├─ static/                 # 上传网页、样式与浏览器逻辑
│  ├─ config.py               # 环境配置
│  ├─ schemas/                # API 请求/响应结构
│  │  └─ risk_assessment.py   # 风险识别结果结构
│  └─ main.py                 # FastAPI 应用入口
├─ .env.example               # 环境变量模板
├─ requirements.txt           # Python 依赖
└─ start.ps1                  # Windows 启动项
```

## 环境准备

本机已有 `D:\soft\Anaconda\envs\py312`（Python 3.12.13），直接复用该 Conda 环境，不需要在项目内再建 `.venv`。在 PowerShell 项目目录运行：

```powershell
conda activate py312
python --version
python -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

`python --version` 应显示 `Python 3.12.x`。若当前 PowerShell 尚未初始化 Conda，可先运行 `D:\soft\Anaconda\shell\condabin\conda-hook.ps1`，再执行 `conda activate py312`。也可以不创建 `.env` 文件，直接在当前 PowerShell 会话中设置 `$env:DEEPSEEK_API_KEY = "你的密钥"`。

在 `.env` 中填写 DeepSeek API Key：

```dotenv
DEEPSEEK_API_KEY=你的密钥
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
MAX_UPLOAD_MB=10
IMAGE_MAX_SIDE=1800
MODEL_TIMEOUT_SECONDS=60
```

`.env` 已加入 Git 忽略规则，不要将真实密钥提交到版本库。

## 启动

```powershell
.\start.ps1
```

或直接运行：

```powershell
conda activate py312
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

请在项目根目录（包含 `app/` 的 `作业1` 目录）运行上述命令。也兼容从 `app/` 子目录执行 `python main.py`；此方式会直接启动服务。

本机浏览器打开 `http://127.0.0.1:8000`。同一局域网手机可使用电脑局域网 IP 访问 `http://电脑IP:8000`；第一阶段仅使用图片选择/上传，尚未启用摄像头拍照，因此不要求 HTTPS。若后续添加浏览器实时摄像头，需通过 HTTPS 或 localhost 安全上下文访问。

## API

- `GET /api/health`：健康检查。
- `POST /api/analyze`：以 `multipart/form-data` 上传字段 `image`，返回场景、风险等级、说明、图片证据、建议、把握度和人工复核标记。
- `GET /docs`：FastAPI 接口文档。

支持 JPEG、PNG、WebP，默认最大 10 MB。服务不会将上传图片写入磁盘；图片仅在请求期间保存在内存并提交给模型服务。

## 风险等级

- 高风险：楼道内电动车/电瓶、飞线充电或明显直接起火风险。
- 中风险：大量堆物影响通行，或大量纸箱、木家具等可燃物。
- 低风险：少量堆物但没有明显通行影响或直接起火风险。
- 无隐患：楼道整洁、通道畅通。
- 非楼道/无法确认：独立标注，不按“无隐患”处理。

识别结果用于辅助筛查，建议结合现场情况核验。
