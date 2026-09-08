# Biomni Next UI 与业务逻辑优化方案

本文档归档 2026-09-08 对 Biomni Next 前端体验（UI/UX）、业务逻辑与底层架构的系统性审查与演进建议。遵循 `AGENTS.md` 工程原则（模块化、最简有效实现、成熟产品模式、向长远设计）。

---

## 一、 页面交互与前端体验（UI/UX）优化

### 1. 空状态引导（Empty State Starter Prompts）
- **现状**：新用户登录或切换至无历史消息的会话时，中央聊天区（`ChatStream`）为空白，缺乏操作引导。
- **方案**：
  - 在无消息时渲染 3~4 个典型生信场景的快捷启动卡片（Starter Prompts），例如：
    - 🧬 **差异表达分析**：“基于 counts.csv 运行 PyDESeq2 负二项模型并绘制火山图”
    - 📊 **单细胞质控**：“分析 scrna_counts.csv 的细胞测序深度与检出基因数分布”
    - ⏳ **生存分析**：“对临床队列 cohort.csv 进行 Kaplan-Meier 生存曲线拟合与双组比较”
    - 🧪 **序列与引物**：“针对目标基因进行敲除 sgRNA 靶点设计与脱靶评分”
  - 提供文件拖拽区域提示（Dropzone），支持直接拖拽 `.csv / .tsv / .h5ad / .fastq` 上传。

### 2. 输入控制台（`InputConsole`）现代体验
- **字体优化**：将输入框从全局 `font-mono text-[13px]` 调整为系统无衬线字体（Sans），仅代码块使用 Mono 字体，改善中文与长篇自然语言阅读体验。
- **高度自适应（Auto-resize）**：消除硬编码的 `min-h-24 resize-none`，采用根据内容行数在 48px ~ 180px 之间自适应伸缩的 Textarea。
- **独立工具栏布局**：将“发送”与“附件”按钮从 `absolute bottom-2 right-2` 浮动遮挡改为底部独立工具栏（左侧放附件管理、运行环境标识，右侧放发送/终止按钮），彻底避免文本滚动到按钮下方的视觉缺陷。
- **优化历史命令漫游**：避免光标移至首行按 `ArrowUp` 误冲刷当前长篇草稿；仅在单行输入或特定组合键时才激活历史 Prompt 切换。

### 3. 原生弹窗与侧边栏折叠
- **淘汰原生 `window.prompt` / `window.confirm`**：[LeftNavigation.tsx](file:///home/zzy/biomni-workspace/biomni-next/services/fusion_web/src/components/sidebar/LeftNavigation.tsx) 中项目重命名与删除替换为行内编辑（Inline Edit）或轻量 Modal，避免阻塞浏览器事件循环。
- **响应式与侧边栏折叠**：为左侧导航与右侧面板增加 Collapse 切换按钮，支持笔记本分屏与窄屏自适应。
- **语言切换入口规范化**：将 Logo 下方的显眼语言按钮下沉至左下角用户设置菜单（Settings Popover）。

### 4. 产物预览面板（Artifact Preview）呈现形式
- **Tab 化整合，避免四栏拥挤**：目前预览产物会撑开第 4 个纵向面板（420px），在普通屏幕上挤压聊天区。应借鉴 Claude Artifacts / Cursor 模式，在右侧栏以 Tab（`[状态与计划 | 产物预览]`）切换或通过抽屉/全屏灯箱打开。
- **生信图表与表格体验增强**：
  - **表格**：针对数万行基因表达表增加列排序、关键词搜索（如快速查找特定基因 `TP53`）与虚拟滚动。
  - **图表**：火山图与热图提供点击全屏放大与滚轮平移缩放（Pan & Zoom）。

---

## 二、 业务逻辑与后端架构优化

### 1. 生信大文件传输升级（Multipart 流式 vs 内存 Base64）
- **现状**：`/chat/sessions/{session_id}/files/upload` 将文件在前端转为 Base64 塞进 JSON，FastAPI 后端在内存中整体解码。
- **问题**：生信测序数据和矩阵（数十 MB 至数 GB）体积膨胀 33%，极易造成内存激增与 OOM。
- **方案**：升级为标准的 `multipart/form-data` 流式直写磁盘（Streaming Directly to Disk），支持大文件断点/分块。

### 2. 真实任务中断（Cancel Execution）闭环
- **现状**：`/runs/{run_id}/cancel` 仅在 SQLite 标态并产生事件，未打断底层 `biomni-runtime` 的 SSE 生成，亦未向 `ExecutorService` 正在执行的子进程下发中断信号。
- **方案**：执行器按 `session_key` / `task_id` 维护活跃进程/线程句柄，Cancel 请求到达时下发 SIGINT / SIGTERM 中断重度计算。

### 3. 清理测试专用硬编码
- 清理 [ArtifactTree.tsx](file:///home/zzy/biomni-workspace/biomni-next/services/fusion_web/src/components/artifacts/ArtifactTree.tsx) 中的 `!activeSessionId.startsWith("fusion-deseq2")` 等魔术判断，产物链接与元数据统一由后端规范提供。

### 4. 单体大文件的分层与模块化拆分
- **后端**：将 1,700 行的 [main.py](file:///home/zzy/biomni-workspace/biomni-next/services/fusion_api/app/main.py) 按领域拆解为 FastAPI `APIRouter`（`routers/auth.py`, `routers/sessions.py`, `routers/artifacts.py`, `routers/runs.py`）。
- **前端**：将 1,070 行的 [useBiomniStore.ts](file:///home/zzy/biomni-workspace/biomni-next/services/fusion_web/src/store/useBiomniStore.ts) 拆解为 Zustand Slices（`chatSlice`, `artifactSlice`, `projectSlice`, `uiSlice`）。

---

## 三、 实施阶段与推荐排期

| 阶段 | 关注重点 | 预期收益 |
|---|---|---|
| **Phase 1: UX 敏捷改进** | 输入框 Sans 字体与自适应高度、Empty State 快捷引导、移除前端硬编码测试判断 | 显著改善科研用户的日常输入与首次使用体验 |
| **Phase 2: 结果与交互升级** | 产物预览面板 Tab 化收拢、生信表格快速过滤与搜索、图像缩放预览、行内重命名 | 解决多栏拥挤，满足生信大表格查验刚需 |
| **Phase 3: 架构可靠性加固** | Multipart 大文件流式直传、Executor 真实进程中断、FastAPI Router 与 Zustand Slices 模块化拆分 | 支持真实场景生信大文件处理与稳定运维 |
