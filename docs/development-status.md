# 知屿模块开发与验收状态

| 模块 | OpenSpec Change | 任务编号 | 状态 | 人工验收 |
| --- | --- | --- | --- | --- |
| P0 账号、会话与个人知识库 | `deliver-zhiyu-workspace` | `1.1–1.10` | `accepted` | 2026-12-02 用户确认验收通过 |
| P1 文档和视频入库、双索引与引用问答 | `deliver-zhiyu-workspace` | `2.1–2.18` | `awaiting_acceptance` | 真实业务联调及独立复审通过，等待用户验收 |

正式任务与完成标记见 [OpenSpec tasks.md](../openspec/changes/deliver-zhiyu-workspace/tasks.md)。

## P0 范围

- 体验账号通过普通注册流程创建，限于独立验收数据库。
- 账号资料通过 `GET /api/v1/auth/me` 展示。资料更新入口留待产品范围与接口另行确认。
- 知识库、目录和文件清单采用账号持久化。文件接收与索引属于后续交付阶段。

## 交付与验证

| 范围 | 实现及验收证据 |
| --- | --- |
| `1.1–1.2` 工程与同源 API | 核对应用入口和 PostgreSQL 连接。浏览器经 Vite 同源代理调用 FastAPI，56 个真实 HTTP 响应覆盖全部 15 个 P0 操作以及状态码、字段、错误与越权边界。 |
| `1.3–1.5` 账号与会话 | 支持注册、登录、刷新恢复、退出、账号切换与失效反馈。真实 PostgreSQL 验证了并发用户名判重、密码哈希、会话过期和撤销。 |
| `1.6–1.9` 知识库与目录 | Alembic `20261201_01` 在 PostgreSQL 16.15 通过升级、模型比对、降级和重新升级。验证了目录归属、并发创建与删除、非空删除拒绝、跨页搜索和只读文件元数据。 |
| `1.10` 浏览器联验 | 1440 px 和 1180 px 两账号流程产生 53 个同源 API 响应，覆盖新增与修改、刷新恢复、目录搜索、非空删除、账号切换和直接访问隔离。补充双标签页验证，以及用两条只读文件元数据验证当前目录检索。 |

从 `backend/` 运行 `uv --no-cache run --no-sync pytest -p no:cacheprovider -q --tb=short`，使用独立 PostgreSQL 库设置 `P0_TEST_DATABASE_URL`，**32 项通过**。从 `frontend/` 运行 `pnpm test`，**11 项通过**，`pnpm run build` 成功。根目录 `openspec validate deliver-zhiyu-workspace --strict` 与 `uvx --from openapi-spec-validator openapi-spec-validator --schema 3.1 docs/api/openapi.yaml` 均通过。

Reviewer 初审发现并发登录时迟到的登录响应可能覆盖另一个标签页已生效的会话。修复后，前端在提交登录结果前核对共享令牌是否已有变更。真实 Chromium 复验了迟到的登录和退出响应均不改变当前账号的有效会话。独立复审已关闭该问题。 [OpenAPI 契约](api/openapi.yaml) · [账号会话规格](../openspec/changes/deliver-zhiyu-workspace/specs/account-session/spec.md)

## 人工复验

登录 JSON 返回 `accessToken`、`tokenType` 和 `user`，后续通过 `Authorization: Bearer <accessToken>` 请求。原 Cookie 登录需要重新登录，已有账号仍可使用。浏览器通过同源存储保存令牌，禁用存储时会话仅在当前页面内存中可用。 [签名密钥配置](api/README.md#p0-同源代理)

本机打开 [知屿工作台](http://127.0.0.1:5173/)。验收服务使用本机 FastAPI 和隔离的 PostgreSQL。

1. 用 [PRD 体验账号](PRD.md#31-登录与注册) 中的 `demo` 登录。打开「P0 文件列表示例」，搜索「笔记」并清除搜索，确认文件清单随查询更新。
2. 新建验收知识库、上层目录及子目录，重命名子目录。刷新后重新打开对应目录，确认数据保留。尝试删除仍有子目录的上层目录，确认服务端拒绝后取消。
3. 在同一浏览器打开第二个标签页，退出 `demo` 并登录 `chenyu`。确认第一个标签页同步账号，且 `chenyu` 的工作台没有 `demo` 的知识库。

本地联调覆盖 HTTP 同源代理的 Authorization 转发。真实 HTTPS 反向代理和部署入口的 `429` 限流仍待部署环境验证。前端构建报告主包体积警告。

2026-12-02 用户确认 P0 验收通过并启动 P1。P0 的 10 项任务已勾选。

## P1 联调记录

- 在隔离环境连接 PostgreSQL 16 与 pgvector、Redis 8.12、RustFS 1.0.4、Elasticsearch 8.17，并使用真实 Celery Worker 和 Beat。文档元数据与任务同事务持久化，验证重复上传、单侧索引失败后续跑、旧版本保留、发布切换、删除及迟到任务处理。
- 百炼真实请求验证 Qwen 结构化输出、1024 维 Embedding、重排和视频理解。博查真实请求返回公开网页结果。Worker 按原视频时间保存视频片段。
- Chromium 在 1440 px 和 1180 px 下用两个独立账号经同源代理联调。验证 Markdown 拖放上传、索引完成、刷新恢复问答、章节引用定位及跨账号拒绝访问。37 秒视频的 30–37 秒片段通过真实问答生成引用，播放器定位在 30 秒，RustFS 返回 `206 Partial Content`。
- 后端含真实服务的测试 **53 项通过**，切换到 Compose 的 Elasticsearch 9.5.7 后全量复跑也通过。前端 **14 项通过**，TypeScript 和 Vite 构建通过，构建提示主包超过 500 kB。Alembic 的升级、降级和模型比对通过。OpenSpec 严格校验及 OpenAPI 3.1 验证通过。
- 独立复审关闭了跨范围历史复用、全文索引故障回退、补召回和回答期间资料变更问题。修改后再次通过真实 Markdown 入库、问答、重建、删除和引用撤销流程。
- 真实 MinerU 4.2.3 在 Windows 使用 `flash` 模式联调。双页 PDF、含标题和表格的 Word、单页 PowerPoint 均通过上传、解析、双索引、问答与原件访问。Chromium 在 1180 px 下打开 PDF 引用，签名地址返回 `200 application/pdf`，预览以 `#page=2` 定位。
- FastAPI 暴露全部 16 个 P1 契约操作，逐项核对操作名、Bearer 鉴权和成功状态码。Compose 的 PostgreSQL、Redis、RustFS 和 Elasticsearch 均通过健康检查。RustFS 1.0.7 的桶初始化、签名读取和默认工作台 CORS 已实测。
- 文件表格验收调整（`2.4`、`2.11`）。新增专用预览与下载 API，删除复用文档删除 API。Chromium 在 1180 px 和 1440 px 下通过真实 API 验证 Markdown 预览、中文原文件名下载、取消删除、搜索结果更新和刷新后文件仍不可见。后端 54 项、前端 15 项测试通过，OpenAPI 契约校验及独立复审通过。

### P1 人工复验

打开本机 [P1 联调工作台](http://127.0.0.1:5184/)。验收服务使用独立数据库。

1. 在「知识库」进入目标目录，点击「上传文件」直接打开系统文件选择器。选中 Markdown、PDF 或短视频后，可在「上传任务」查看进度。在文件表格点击「预览」「下载」或「删除」，删除需要确认。Word 和 PowerPoint 的正文在索引发布后可预览。选中文件可重建索引。
2. 打开「智能问答」，选择对应文档并提问。刷新页面可以恢复当前对话和生成状态。点击正文引用编号，再选择「查看原文」，核对 PDF、Word、TXT、Markdown 和 PPT 的定位及高亮。视频引用可跳到对应时间。
3. 切换到另一个账号，确认知识库、任务及历史会话按账号隔离。

本轮文档样本使用原生 MinerU，Compose 的 MinerU 镜像与默认 `basic` 模式尚未复验。OpenSpec 当前为 `10/68`，P1 对应任务在人工验收通过后勾选。 [运行配置](../backend/README.md#p1-文档入库和引用问答) · [P1 契约](api/openapi.yaml)

### Agentic RAG 与原文高亮复验

- 已在隔离库验证 TXT 迁移与入库、知识库检索和问答引用。真实 Qwen 和博查验证了联网工具与网页引用。
- 后端全量 68 项及前端 19 项测试通过，前端构建、OpenAPI 3.1 和 OpenSpec 严格校验通过。独立复审通过，保留 P1 人工验收状态。
- 在 1180 px 的 Chromium 中使用真实 API、RustFS 和入库数据验证文本 PDF、扫描 PDF、Word、TXT、Markdown 与 PPT 的编号、原文定位和高亮。扫描 PDF 由真实 MinerU 4.2.3 生成坐标。测试浏览器针对隔离环境允许了本机网络读取。
- 联网查询生成隔离会话内容和知识库片段，复用已发送的公开检索词，并拦截可识别的敏感模式。用户直接输入问题中的未标注私密文本仍依赖模型识别。保留逐轮联网授权。
