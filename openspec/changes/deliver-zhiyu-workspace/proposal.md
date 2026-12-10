## Why

知屿已有三个业务模块的桌面原型、FastAPI 骨架和 OpenAPI 草案。核心流程需要接入真实会话、数据持久化和异步服务，才能按阶段验收从资料入库、带引用问答到采集整理和模拟面试的完整体验。 [PRD](../../../docs/PRD.md) · [前端原型设计](../../../docs/前端原型设计文档.md) · [后端现状](../../../backend/README.md)

## What Changes

- P0 交付用户名注册与登录、刷新恢复、退出、知识库与多级目录持久化，以及按用户隔离的文件列表。
- P1 交付文档与视频逐文件上传、处理进度和失败重试、双索引发布与重建、限定范围的问答和原文引用。P0 + P1 构成首个可独立验收版本。
- P2 使用 LangGraph 编排采集 Agent 和筛选 Agent，交付网页采集、真实工具记录、候选文章持久化、Markdown 整理与版本管理，以及向指定知识库目录导入。
- P3 交付岗位和候选人管理、简历解析、定向出题、有序题集、文字及录音作答、续答、转写和面试表现报告。 [PRD 迭代顺序](../../../docs/PRD.md#10-后续迭代建议)

## Capabilities

### New Capabilities

- `account-session` 支持用户名注册、登录、会话恢复和退出。
- `knowledge-workspace` 管理个人知识库、目录树与目录文件列表。
- `document-ingestion` 处理上传、解析、双索引发布、重建和删除。
- `cited-knowledge-qa` 提供授权范围内的问答、会话历史及可定位引用。
- `web-collection` 执行网页采集并保存结果和真实工具调用记录。
- `markdown-organization` 支持文章生成、编辑、版本管理与按版本入库。
- `interview-question-sets` 支持岗位、候选人及简历管理，使用授权知识资料定向出题，管理已保存题目及有序题目集。
- `interview-practice` 支持逐题作答、恢复、转写和评审报告。

### Modified Capabilities

## Impact

- 前端沿用桌面工作台及现有模块入口，补齐认证页并分阶段接入业务 API。后端在现有 FastAPI 骨架内增加领域服务和迁移。 [前端原型设计](../../../docs/前端原型设计文档.md) · [后端说明](../../../backend/README.md)
- 以 `x-phase` 标注的 OpenAPI 草案作为逐阶段联调起点。外部服务按阶段接入 PostgreSQL、RustFS、Celery + Redis、Elasticsearch、pgvector、文档与模型服务、博查和 ASR。 [接口契约草案](../../../docs/api/openapi.yaml) · [技术架构](../../../docs/architecture.md)
