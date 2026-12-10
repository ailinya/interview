# 知屿 API 契约

契约版本为 `0.1.0`，服务地址为同源 `/api/v1`。契约包含 80 个 HTTP 操作，对应 P0 15 个、P1 18 个、P2 20 个、P3 27 个。各操作通过 `x-phase` 标明交付阶段。 [OpenAPI 3.1 契约](openapi.yaml)

## 项目基线

项目当前已有 React 工作台原型。知识库页面使用浏览器本地数据。FastAPI 骨架提供健康检查和通用错误处理，业务路由随 OpenSpec 阶段接入。账号恢复、所有权校验、长任务和持久化由本契约定义。 [PRD](../PRD.md) · [技术架构](../architecture.md) · [OpenSpec 任务](../../openspec/changes/deliver-zhiyu-workspace/tasks.md) · [前端原型](../前端原型设计文档.md)

| 阶段 | 用户流程 | 业务资源 |
| --- | --- | --- |
| P0 | 注册、登录、刷新恢复、退出、维护知识库与文件夹、查看文件列表 | 用户、会话、知识库、目录 |
| P1 | 上传资料、索引、重试、打开文件、提问、恢复历史、跳转引用 | 文档、索引任务、会话、问答轮次、文档／视频／网页引用 |
| P2 | 采集网页、查看工具记录、收藏、生成和编辑 Markdown、按指定版本入库 | 采集任务、工具调用、素材、整理任务、文章及版本 |
| P3 | 生成题目、保存并编排题目集、文字和录音作答、续答、读取报告 | 生成任务、题目、题目集、场次、录音、回答、转写、评审 |

文章入库复用 P1 的文档索引，定向出题复用 P1 的检索。题目集和生成结果均可创建场次，文字作答和面试评估可在没有音频的场次联调。

## HTTP 约定

- **认证与授权**。注册返回用户资料。登录返回 `accessToken`、`tokenType` 和 `user`。受保护的 API 通过 `Authorization: Bearer <accessToken>` 鉴权，缺少有效令牌时返回 `401` 和 `WWW-Authenticate: Bearer`。刷新通过 `GET /auth/me` 恢复身份，退出撤销服务端会话。携带浏览器来源的状态变更请求优先校验 `Origin`，缺失时校验 `Referer`，来源不符返回 `403`。无来源头的 API 客户端可直接发送请求。普通用户的主体和所有者由后端确定。资源不存在、越权或关联关系不成立时返回 `404`。
- **请求与分页**。JSON 字段用 camelCase，ID 使用 UUID，时间使用 UTC RFC 3339。文件使用 `multipart/form-data`，逐文件提交。列表统一返回 `items` 和可空的 `nextCursor`，默认每页 20，最多 100。游标为不透明值，下一页沿用原筛选参数。目录和文件默认按名称、ID 升序，问答和工具调用按业务序号升序，其他列表默认按创建时间和 ID 降序。
- **任务与幂等**。`202` 表示已受理，使用 `Location` 查询当前状态。客户端在任务到达终态后停止轮询。带 `Idempotency-Key` 的操作按账号、操作和路径记录键，从首次受理起至少保留 24 小时。相同键及相同请求重放首次受理结果，键对应不同请求时返回 `409`。上传按表单字段与文件内容比较。`429` 或 `503` 的响应可用 `Retry-After` 指定建议等待时间。
- **文件访问**。播放或下载先访问业务接口并检查授权。默认以 `303` 返回短期签名地址。浏览器发送 `Accept: application/json` 时，以 `200` 和 `{url}` 取得地址并直接加载媒体。签名 URL 不应作为持久数据保存。视频定位单位为毫秒，文档页码从 1 起算。
- **知识库文件操作**。`GET /documents/{documentId}/preview` 返回预览地址或 Word、PowerPoint 的正文。`GET /documents/{documentId}/download` 返回保留原文件名的附件下载地址。`DELETE /documents/{documentId}` 删除文件并撤销检索可见性。
- **错误**。错误正文采用 `application/problem+json`，包含 `type`、`title`、`status` 和 `code`，可附 `requestId`、面向用户的 `detail` 和字段错误。客户端可按稳定的 `code` 匹配业务分支。业务任务查询返回 `200` 时，仍需根据任务状态和 `failure` 处理异步失败。

| HTTP | 常见业务错误 |
| --- | --- |
| `401` | `AUTH_REQUIRED`、`INVALID_CREDENTIALS` |
| `403` | `UNTRUSTED_ORIGIN` |
| `404` | `RESOURCE_NOT_FOUND`、`RELATED_RESOURCE_NOT_FOUND` |
| `409` | `USERNAME_TAKEN`、`NAME_CONFLICT`、`CONTAINER_NOT_EMPTY`、`IDEMPOTENCY_CONFLICT`、`INVALID_STATE` 等 |
| `412` / `428` | `ARTICLE_VERSION_CONFLICT` / `ARTICLE_VERSION_REQUIRED` |
| `413` / `415` | `FILE_TOO_LARGE` / `UNSUPPORTED_FILE_TYPE` |
| `422` / `429` | `VALIDATION_FAILED` / `RATE_LIMITED` |
| `500` / `503` | `INTERNAL_ERROR` / `SERVICE_UNAVAILABLE` |

## 关键状态与恢复

| 流程 | 前端依据 |
| --- | --- |
| 文档索引 | 从上传响应取得 `documentId` 和 `jobId`。任务失败时查看 `stage` 和 `failure.retryable`。重建期间通过 `publishedVersionId` 判断旧版本是否仍可检索。 |
| 引用问答 | 提交问题时选择一个授权范围，逐轮控制联网。用会话 ID 和轮次 ID 恢复原始问题、回答和引用。正文编号与引用的 `number` 对应。`evidenceStatus=insufficient` 提示证据不足。文档引用携带 `documentVersionId` 和 `chunkId` 请求预览。视频引用用 `startMs` 定位。 |
| 网页采集 | 通过 `resultStatus=partial` 提示部分成功，通过工具调用接口按真实顺序展示调用、耗时和失败原因。重试保留已获取的素材与既有执行记录。 |
| 文章保存和导入 | 读取文章后用 `If-Match` 提交保存。发生 `412` 时保留本地草稿并读取服务端版本。导入传具体 `articleVersionId` 和目标目录，同一版本与目录返回已有文档和任务。 |
| 面试作答 | 使用场次快照题目的 ID 提交回答。录音先上传，再以返回的音频 ID 登记回答。提交后可继续，刷新用同一场次查询。 |
| 转写和报告 | 转写失败时重试原录音，或提交修正文。全部题目提交并请求完成后，等待每题具备可用文本再启动评审。冻结评审输入后，评审重试沿用同一输入。 |

## 设计采用的默认值

- 问答采用持久化轮次和轮询。每个会话同时执行一轮，文件夹问答覆盖可访问的后代。浏览器可从轮次接口拿到最终答复。
- 删除知识库或目录时要求容器为空。知识库名称按账号判重，目录名称按同一知识库及父级判重。新增的字段长度、题量和批量数量在 Schema 中标注。
- 已保存的文章使用 ETag 做自动保存的并发保护。文件通过短期签名地址打开。具体文件支持格式、体积、视频分段及 ASR 音频限制由服务联调确认。Mem0 的用户界面按跨会话记忆的启用需求另行确定。
- P3 新出题任务提交 `positionId`、`candidateId` 和知识库、文件夹或文档范围。候选人须匹配岗位且简历解析成功。历史资料和主题任务可按原配置查询和重试。

## 规范依据

- OpenAPI 3.1 描述 HTTP 路径、Bearer 认证、头字段、联合 Schema 与 multipart 表单。 [OpenAPI 3.1 规范](https://spec.openapis.org/oas/v3.1.0)
- 统一 HTTP 错误采用 Problem Details，并扩展业务错误码和字段错误。 [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457.html)
- 上传字段与文件在同一个 multipart 请求中发送，以对应 FastAPI 的文件与表单解析方式。 [FastAPI 文件请求](https://fastapi.tiangolo.com/tutorial/request-files/)

## 接口索引

下表的路径均相对于 `/api/v1`。请求字段与错误响应见 OpenAPI 中相同的 `operationId`。

### 账号与会话（4）

| 阶段 | 方法 | 路径 | 操作 | operationId |
| --- | --- | --- | --- | --- |
| P0 | POST | `/auth/register` | 注册账号 | `registerUser` |
| P0 | POST | `/auth/login` | 登录并建立会话 | `loginUser` |
| P0 | GET | `/auth/me` | 读取当前账号 | `getCurrentUser` |
| P0 | POST | `/auth/logout` | 退出当前会话 | `logoutUser` |

### 知识库与目录（11）

| 阶段 | 方法 | 路径 | 操作 | operationId |
| --- | --- | --- | --- | --- |
| P0 | GET | `/knowledge-bases` | 列出知识库 | `listKnowledgeBases` |
| P0 | POST | `/knowledge-bases` | 创建知识库 | `createKnowledgeBase` |
| P0 | GET | `/knowledge-bases/{knowledgeBaseId}` | 读取知识库 | `getKnowledgeBase` |
| P0 | PATCH | `/knowledge-bases/{knowledgeBaseId}` | 更新知识库 | `updateKnowledgeBase` |
| P0 | DELETE | `/knowledge-bases/{knowledgeBaseId}` | 删除空知识库 | `deleteKnowledgeBase` |
| P0 | GET | `/knowledge-bases/{knowledgeBaseId}/folders` | 列出指定目录的直接子目录 | `listFolders` |
| P0 | POST | `/knowledge-bases/{knowledgeBaseId}/folders` | 创建子目录 | `createFolder` |
| P0 | GET | `/knowledge-bases/{knowledgeBaseId}/folders/{folderId}` | 读取目录 | `getFolder` |
| P0 | PATCH | `/knowledge-bases/{knowledgeBaseId}/folders/{folderId}` | 重命名目录 | `renameFolder` |
| P0 | DELETE | `/knowledge-bases/{knowledgeBaseId}/folders/{folderId}` | 删除空目录 | `deleteFolder` |
| P0 | GET | `/knowledge-bases/{knowledgeBaseId}/documents` | 列出指定目录的直接文件 | `listDocuments` |

### 文档与上传任务（8）

| 阶段 | 方法 | 路径 | 操作 | operationId |
| --- | --- | --- | --- | --- |
| P1 | POST | `/documents` | 上传单个原始文件 | `uploadDocument` |
| P1 | GET | `/documents/{documentId}` | 读取文档元数据 | `getDocument` |
| P1 | DELETE | `/documents/{documentId}` | 删除文档并撤销检索可见性 | `deleteDocument` |
| P1 | GET | `/documents/{documentId}/content` | 打开或下载原文件 | `openDocumentContent` |
| P1 | POST | `/documents/{documentId}/reindex` | 为文档创建重建索引任务 | `reindexDocument` |
| P1 | GET | `/documents/jobs` | 查询上传与索引任务列表 | `listDocumentJobs` |
| P1 | GET | `/documents/jobs/{jobId}` | 读取索引任务状态 | `getDocumentJob` |
| P1 | POST | `/documents/jobs/{jobId}/retry` | 重试索引任务失败阶段 | `retryDocumentJob` |

### 引用问答（8）

| 阶段 | 方法 | 路径 | 操作 | operationId |
| --- | --- | --- | --- | --- |
| P1 | GET | `/knowledge-chat/sessions` | 读取问答会话列表 | `listChatSessions` |
| P1 | POST | `/knowledge-chat/sessions` | 创建问答会话 | `createChatSession` |
| P1 | GET | `/knowledge-chat/sessions/{sessionId}` | 读取问答会话 | `getChatSession` |
| P1 | DELETE | `/knowledge-chat/sessions/{sessionId}` | 删除问答会话 | `deleteChatSession` |
| P1 | GET | `/knowledge-chat/sessions/{sessionId}/turns` | 按对话顺序读取历史问答 | `listChatTurns` |
| P1 | POST | `/knowledge-chat/sessions/{sessionId}/turns` | 提交本轮问题 | `submitChatTurn` |
| P1 | GET | `/knowledge-chat/sessions/{sessionId}/turns/{turnId}` | 读取问答生成状态和引用 | `getChatTurn` |
| P1 | POST | `/knowledge-chat/sessions/{sessionId}/turns/{turnId}/retry` | 用原问题和范围重试问答 | `retryChatTurn` |

### 网页采集（9）

| 阶段 | 方法 | 路径 | 操作 | operationId |
| --- | --- | --- | --- | --- |
| P2 | GET | `/collection-tasks` | 列出采集任务 | `listCollectionTasks` |
| P2 | POST | `/collection-tasks` | 提交网页采集目标 | `createCollectionTask` |
| P2 | GET | `/collection-tasks/{taskId}` | 查看采集状态与结果概览 | `getCollectionTask` |
| P2 | POST | `/collection-tasks/{taskId}/retry` | 重试采集任务 | `retryCollectionTask` |
| P2 | GET | `/collection-tasks/{taskId}/tool-calls` | 查看实际工具调用记录 | `listCollectionToolCalls` |
| P2 | GET | `/collection-tasks/{taskId}/materials` | 读取采集任务已采纳的可用素材 | `listCollectionTaskMaterials` |
| P2 | GET | `/collected-materials` | 检索已采集素材 | `listCollectedMaterials` |
| P2 | GET | `/collected-materials/{materialId}` | 读取素材正文和原始来源 | `getCollectedMaterial` |
| P2 | PATCH | `/collected-materials/{materialId}` | 设置素材收藏状态 | `setMaterialFavorite` |

### 文章整理（11）

| 阶段 | 方法 | 路径 | 操作 | operationId |
| --- | --- | --- | --- | --- |
| P2 | POST | `/material-organizations` | 提交 Markdown 整理任务 | `createOrganization` |
| P2 | GET | `/material-organizations/{taskId}` | 读取整理进度和生成文章 ID | `getOrganization` |
| P2 | POST | `/material-organizations/{taskId}/retry` | 重试整理任务 | `retryOrganization` |
| P2 | GET | `/articles` | 搜索及列出整理文章 | `listArticles` |
| P2 | POST | `/articles/batch-delete` | 批量删除整理文章 | `deleteArticles` |
| P2 | GET | `/articles/{articleId}` | 读取当前文章版本 | `getArticle` |
| P2 | PATCH | `/articles/{articleId}` | 保存标题或 Markdown 新版本 | `updateArticle` |
| P2 | DELETE | `/articles/{articleId}` | 删除整理文章 | `deleteArticle` |
| P2 | GET | `/articles/{articleId}/versions` | 读取文章版本列表 | `listArticleVersions` |
| P2 | GET | `/articles/{articleId}/versions/{articleVersionId}` | 读取指定版本正文及原始来源 | `getArticleVersion` |
| P2 | POST | `/articles/{articleId}/imports` | 把指定文章版本导入已选目录 | `importArticleVersion` |

### 岗位与候选人（7）

| 阶段 | 方法 | 路径 | 用途 | operationId |
| --- | --- | --- | --- | --- |
| P3 | GET | `/positions` | 浏览和筛选本账号的岗位 | `listInterviewPositions` |
| P3 | POST | `/positions` | 新建岗位 | `createInterviewPosition` |
| P3 | PATCH | `/positions/{positionId}` | 更新岗位状态 | `updateInterviewPositionStatus` |
| P3 | GET | `/candidates` | 按岗位或解析状态查询候选人 | `listInterviewCandidates` |
| P3 | POST | `/candidates` | 上传候选人资料和 PDF 或 DOCX 简历 | `uploadInterviewCandidate` |
| P3 | GET | `/candidates/{candidateId}` | 读取候选人和已解析正文 | `getInterviewCandidate` |
| P3 | POST | `/candidates/{candidateId}/retry` | 重试简历解析 | `retryInterviewCandidateResume` |

### 出题与题目集（13）

| 阶段 | 方法 | 路径 | 操作 | operationId |
| --- | --- | --- | --- | --- |
| P3 | POST | `/questions/generations` | 按岗位、候选人和知识资料提交定向出题任务 | `createQuestionGeneration` |
| P3 | GET | `/questions/generations/{generationId}` | 查询出题进度和生成结果 | `getQuestionGeneration` |
| P3 | POST | `/questions/generations/{generationId}/retry` | 重试失败的出题任务 | `retryQuestionGeneration` |
| P3 | GET | `/saved-questions` | 搜索和筛选已保存题目 | `listSavedQuestions` |
| P3 | POST | `/saved-questions` | 保存生成结果中的单道题 | `saveQuestion` |
| P3 | GET | `/saved-questions/{questionId}` | 查看已保存题目及评分标准 | `getSavedQuestion` |
| P3 | PATCH | `/saved-questions/{questionId}` | 编辑已保存题目 | `updateSavedQuestion` |
| P3 | DELETE | `/saved-questions/{questionId}` | 删除未被题目集引用的已保存题目 | `deleteSavedQuestion` |
| P3 | GET | `/question-sets` | 列出已保存的题目集 | `listQuestionSets` |
| P3 | POST | `/question-sets` | 按指定顺序保存题目集 | `createQuestionSet` |
| P3 | GET | `/question-sets/{questionSetId}` | 按顺序读取题目集 | `getQuestionSet` |
| P3 | PATCH | `/question-sets/{questionSetId}` | 更新题目集名称或题目顺序 | `updateQuestionSet` |
| P3 | DELETE | `/question-sets/{questionSetId}` | 删除题目集 | `deleteQuestionSet` |

### 面试与报告（14）

| 阶段 | 方法 | 路径 | 操作 | operationId |
| --- | --- | --- | --- | --- |
| P3 | GET | `/interviews` | 列出可续答和可查看报告的场次 | `listInterviews` |
| P3 | POST | `/interviews` | 创建场次并保存题目快照 | `createInterview` |
| P3 | GET | `/interviews/{interviewId}` | 恢复原面试场次、回答及进度 | `getInterview` |
| P3 | POST | `/audio` | 上传单题录音文件 | `uploadAnswerAudio` |
| P3 | GET | `/audio/{audioId}` | 读取录音对象元数据 | `getAnswerAudio` |
| P3 | GET | `/audio/{audioId}/content` | 打开鉴权后的录音播放地址 | `openAnswerAudio` |
| P3 | PUT | `/interviews/{interviewId}/questions/{interviewQuestionId}/answer` | 提交此题的文字或已上传录音 | `submitInterviewAnswer` |
| P3 | GET | `/answers/{answerId}` | 查询回答及当前转写状态 | `getInterviewAnswer` |
| P3 | GET | `/answers/{answerId}/transcription` | 读取转写任务状态 | `getAnswerTranscription` |
| P3 | POST | `/answers/{answerId}/transcription/retry` | 复用原始录音重试转写 | `retryAnswerTranscription` |
| P3 | PUT | `/answers/{answerId}/transcript` | 为录音回答保存修正文本 | `correctAnswerTranscript` |
| P3 | POST | `/interviews/{interviewId}/finish` | 登记完成请求并等待评审就绪 | `finishInterview` |
| P3 | GET | `/evaluations/{evaluationId}` | 读取评审状态和结构化报告 | `getEvaluation` |
| P3 | POST | `/evaluations/{evaluationId}/retry` | 使用原冻结输入重试评审 | `retryEvaluation` |

## P0 同源代理

账号密码使用 pwdlib 的 Argon2id 哈希。已有 PBKDF2 密码在成功登录时自动升级。新会话使用 PyJWT 签发的 HS256 JWT，通过登录 JSON 交付。后端验证签名、有效期和会话记录，退出即时撤销。此前仅使用 Cookie 的客户端在升级后需要重新登录。

各环境应通过 `SESSION_SECRET` 设置独立的服务端签名密钥，同一环境的后端实例使用同一密钥。可运行 `python -c "import secrets; print(secrets.token_urlsafe(32))"` 生成。更换密钥会使该环境此前签发的 JWT 失效。

本地 Vite 将 `/api/v1/*` 原路径转发到 `http://127.0.0.1:8000`，保留浏览器使用的 Host 和 Origin。可用 `VITE_API_PROXY_TARGET` 指定本地后端地址。浏览器对当前页面的同源地址发请求。

P0 工作台通过同源浏览器存储保存访问令牌，用于刷新恢复和跨标签页同步。读取和写入个人数据或退出时，工作台还携带 `X-Expected-User-Id`。服务端校验 Bearer 令牌对应的账号，账号不符时返回 `401 AUTH_REQUIRED`。恢复身份的 `GET /auth/me` 可省略预期账号头。

HTTPS 部署由同一个公开站点提供前端静态资源，并将 `/api/v1/*` 转发给 FastAPI。保留请求路径、Authorization、Origin 和 Referer。后端的 `APP_ORIGIN` 填写完整公开 Origin，例如 `https://zhiyu.example.com`。`SESSION_TTL_SECONDS` 默认 604800 秒。认证频率限制的 429 响应由部署入口按契约提供。

## 验证与联调

```powershell
python -m openapi_spec_validator --schema 3.1 docs/api/openapi.yaml
```

从项目根目录执行。已用 `openapi-spec-validator` 0.9.0 通过规范校验，并检查本地引用、请求与响应示例、6 种无效请求以及接口索引的一致性。

后端接入后，可根据契约生成 TypeScript 类型或 Mock，并用双账号、失败重试、刷新恢复与并发请求覆盖真实联调场景。业务接口的实际行为随各阶段联调验证。
