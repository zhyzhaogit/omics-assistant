# 组学助手 v3 · Omics Assistant

**中文** | [English](README.en.md)

组学助手是面向组学研究的独立、自托管分析工作台。你可以在项目中上传研究数据、核对实验设计、跟踪 Python、Bash 或 R 的执行过程，并在分享报告前对照代码、表格、图形与运行记录。

[v3.2.0](omics_assistant/version.py) 的独立部署使用本仓库维护的智能体、技能目录和执行服务。已有工作台请先阅读[升级说明](DETAILS.md#moving-to-v3)。

## 从源码快速启动

准备一份新的 v3 源码，启动 Docker 引擎并安装 Compose 插件。首次构建需要联网。以下命令均在包含 [docker-compose.yml](docker-compose.yml) 的仓库根目录执行。

发布页的 `omics-assistant-v3.2.0.zip` 包含完整工作台的 Compose 配置。wheel 和 Python 源码包供单独安装服务模块使用。

### 1. 配置本地账号和模型

```bash
cp -n .env.example .env
```

在本机编辑 `.env`。复制命令会保留已有文件。请将密码和密钥保存在本机，提交代码或反馈问题时移除凭据。

**同机并行试用**　Compose 默认项目名为 `omics-assistant`。同名项目会复用已有服务和数据卷。请在新副本的 `.env` 中同时指定未使用的项目名和端口，例如 `COMPOSE_PROJECT_NAME=omics-trial` 和 `BIOMNI_DEV_PORT=18012`。启动、检查和停止时都在该副本中执行命令，访问地址使用对应端口。

- 保留 `BIOMNI_AUTH_MODE=local`，设置用户名 `BIOMNI_LOCAL_USERNAME` 和非空密码 `BIOMNI_LOCAL_PASSWORD`。模板默认允许自行注册，单人使用时可设置 `BIOMNI_ALLOW_REGISTER=false`。
- 参照 [.env.example](.env.example)，在本地副本中启用一组模型配置，填写 `BIOMNI_SOURCE`、`BIOMNI_LLM_MODEL` 及对应凭据。选择支持工具调用的模型。使用 OpenAI 兼容接口时，设置 `BIOMNI_SOURCE=Custom`，填写 `BIOMNI_CUSTOM_BASE_URL` 和 `BIOMNI_CUSTOM_API_KEY`。
- 默认 R 执行器提供基础 R 环境。如需预装 DESeq2、edgeR 和 limma，在构建前设置 `BIOMNI_EXECUTOR_R_DOCKERFILE=docker/standalone/Dockerfile.executor-r-omics`。

### 2. 构建并启动工作台

```bash
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml up --build -d
docker compose -f docker-compose.yml ps
```

等待 5 个服务都显示 `healthy`。打开 `http://127.0.0.1:18002/health`，确认 API 进程返回 `{"status":"ok","service":"omics-assistant-api"}`。再访问 `http://127.0.0.1:18002/app/`，使用本地账号登录。若端口已被占用，将 `BIOMNI_DEV_PORT` 改为空闲端口，重新执行启动步骤，并同步修改两个访问地址中的端口。

### 3. 用示例文件核对上传结果

在项目对话中添加 [counts.csv](examples/rna_seq_mini/counts.csv) 和 [metadata.csv](examples/rna_seq_mini/metadata.csv)。请模型将计数矩阵的样本列与元数据的 `sample` 列逐一匹配，报告缺失或重复的 ID，并按 `condition` 统计样本数。

示例包含 **20 个基因和 6 个完全匹配的样本 ID**，其中 `control` 和 `treated` 各 3 个样本。请对照执行记录核实这些数字。若登录成功但模型请求失败，检查模型名称、凭据及运行时容器到模型接口的网络连接。

### 4. 停止服务

```bash
docker compose -f docker-compose.yml stop
```

数据库、工作区、项目软件包和执行器状态使用命名卷保存。删除卷会清空其中的数据。

## 工作流与适用范围

- **项目与任务**　通过对话或课题向导检查上传文件、指定比较组。批准计划前核实样本独立性、配对关系和批次效应。模型请求可能将研究上下文发送给配置的模型服务商。
- **附件与重试**　从项目首页添加附件会新建任务。同名文件默认保留原件。重试从原消息恢复输入、研究设计和先前对话，草稿可留给下一轮。原始文件有变动时，请选择当前文件发起新分析。
- **研究方案**　在 `/app/protocols` 选择分阶段执行的方案。批量 RNA 测序方案针对两个独立组，在相同样本的 `log2(CPM + 1)` 上分别运行 Python 双侧 Welch t 检验和 R 等方差双样本 t 检验。两组结果各自进行 BH 校正。详见[方法与输入限制](DETAILS.md#protocol-methods)。
- **技能**　在 `/app/skills` 用中英文搜索 93 份第一方指南，查看输入条件、版本和参考资料。你可以在消息中指定指南，或让助手按问题查找。在任务卷宗中可以核对实际读取的正文和资源摘要。旧版 92 个入口的去向、范围和验证结果见[逐项清单](docs/skill-coverage.tsv)和[验证说明](docs/skill-validation.md)。
- **结果复核**　从带报告的回复打开对应那次运行的报告、签核记录和卷宗。SHA-256 校验用于核对归档文件与清单是否一致。解释验证结果前请查看[回放验证范围](DETAILS.md#run-evidence)。

## 从 Biomni 迁移

v3 的 Python 发行包名为 `omics-assistant`，导入名为 `omics_assistant`。运行时源码迁至 `services/agent_runtime/`，Compose 服务名沿用 `biomni-runtime`。保留已有 `BIOMNI_*` 配置键、Cookie 和项目 ID。独立部署使用上传文件，不自动下载数据湖。v3 发行范围排除旧版 Biomni 包、环境脚本及上游技能库。

组学助手源自基于斯坦福 [Biomni](https://github.com/snap-stanford/Biomni) 构建的工作台，保留上游作者 Biomni Team 的署名。详见 [Apache-2.0 许可证](LICENSE)、[来源与修改声明](NOTICE)及[数据和第三方使用条款](license_info.md)。

[架构与迁移](DETAILS.md) · [设计规范](DESIGN.md) · [贡献指南](CONTRIBUTING.md)
