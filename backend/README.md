# 知屿后端

使用 Python 3.12+、FastAPI、SQLAlchemy 和 Alembic。P0 提供健康检查、账号会话、知识库和目录管理，以及鉴权后的直属文件列表。业务接口以 [OpenAPI 契约](../docs/api/openapi.yaml) 为准。

## 本地启动

先启动 PostgreSQL 16 或更高版本，并在根目录 `.env` 或进程环境配置 `DATABASE_URL`。在 `backend/` 中执行以下命令。

```powershell
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

另开终端访问健康检查。

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
```

在 `backend/` 中运行 `uv run pytest` 检查应用入口、P0 路由和 HTTP 错误响应。用独立测试库设置 `P0_TEST_DATABASE_URL` 后，同一命令还会执行 PostgreSQL 端点测试。测试会在该库中创建临时 schema，应用 Alembic 迁移，并在结束时清理该 schema。测试库用户需要创建 schema 的权限。

## P1 文档入库和引用问答

在仓库根目录启动 PostgreSQL、Redis、RustFS 和 Elasticsearch。

```powershell
docker compose up -d --wait
```

在根目录 `.env` 配置 `MINERU_API_TOKEN`，默认 `MINERU_API_BASE` 为 `https://mineru.net`。Worker 会将 PDF、Word 和 PowerPoint 文件发送到 MinerU 官方在线 API 解析。配置或更新 Token 后重启 Worker。[MinerU API 文档](https://mineru.net/apiManage/docs)

在 `backend/` 运行 `uv sync` 和 `uv run alembic upgrade head`。使用两个终端启动 Worker 和补发调度器。

```powershell
uv run celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=INFO
uv run celery -A app.workers.celery_app:celery_app beat --loglevel=INFO
```

Worker 与 API 共用数据库、Redis、RustFS、Elasticsearch 和模型配置。Windows 开发使用 Celery 的 `solo` 进程池。任务状态与结果保存在 PostgreSQL。Beat 周期触发待投递补发和异常中断恢复。生产环境只启动一个 Beat 实例。

设置 `DASHSCOPE_API_KEY` 后可执行文档向量化、视频解析和问答。设置 `WEB_SEARCH_API_KEY` 后，用户可在单轮内开启博查检索。默认视频上限为 3600 秒，每约 30 秒采样一段，引用时间按原视频计。Markdown 在 Worker 内解析。

浏览器通过短期签名地址读取文件。部署时为 `RUSTFS_PUBLIC_ENDPOINT` 设置浏览器可达的对象地址，并将工作台公开来源加入 RustFS 的 `RUSTFS_CORS_ALLOWED_ORIGINS`。浏览器拉取 PDF、TXT 和 Markdown 的原文引用预览需要该来源获准，视频的对象地址需支持字节范围请求。 [API 契约](../docs/api/README.md#http-约定)

迁移 `20261203_01` 增加 TXT 文档类型。存在 TXT 文档时，降级到旧版前需先处理这些记录，旧版数据库约束不支持该类型。

## P2 网页采集与文章整理

在 P1 的基础设施上运行 `uv sync` 和 `uv run alembic upgrade head`，随后重启 API、Worker 和 Beat。设置 `DASHSCOPE_API_KEY` 以启用筛选与整理，设置 `WEB_SEARCH_API_KEY` 以启用关键词和自然语言目标采集。采集 Worker 需要读取公开 HTTP(S) 网页的网络权限。

迁移 `20261207_01` 和 `20261207_02` 建立采集、整理、文章版本及导入表。采集检查点使用独立的 PostgreSQL schema，Worker 在首次执行时初始化检查点表。Worker 的数据库账号需要该 schema 的使用和建表权限。任务重试沿用原业务 ID，保留已保存的素材和实际工具记录。

导入会将用户选择的文章版本存为 Markdown，沿用文档索引和重试流程。用户可在导入对话框或「上传任务」中读取索引进度。提供 `P0_TEST_DATABASE_URL` 和 `P2_TEST_DATABASE_URL` 可运行采集与整理的 PostgreSQL 集成测试。 [API 契约](../docs/api/README.md#网页采集9)

## 目录

- `app/api/v1/` 放 `/api/v1` 的路由。
- `app/core/` 放配置、公共错误处理、日志和安全。
- `app/modules/` 放账号、知识库、文档、任务、检索、问答、采集、整理、出题、题集和面试的业务代码。文档模块用 `models.py` 放 SQLAlchemy 模型，`repository.py` 放数据库查询，`service.py` 放文档业务规则。后台入库由 `ingestion.py` 编排，按文件类型调用 `parsers/` 提取正文和来源定位。
- `app/ai/` 放模型适配、Agent、工具、Prompt 和工作流。
- `app/infrastructure/` 放数据库、对象存储、检索、队列、缓存、网页搜索和语音识别适配。
- `app/workers/` 放 Celery 启动入口和各业务任务入口。
- `migrations/` 管理全项目的 Alembic 迁移。P0 迁移 `20261201_01` 建立用户、会话、知识库、文件夹与文档元数据。
- `tests/` 放启动检查、共享测试配置和单元、集成、契约测试。

P0–P3 的目录和模块文件已建立。尚待开发的模块用文件说明标明阶段和职责，业务接口、Worker 和外部集成按 [OpenSpec 任务](../openspec/changes/deliver-zhiyu-workspace/tasks.md) 接入。
