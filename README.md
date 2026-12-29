# 组学助手 · Omics Assistant

**中文** · [English](README.en.md)　 [![CI](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml)

**自托管的组学分析工作台。** 上传数据，用中文或英文描述研究问题，跟踪 Python、R 和 Bash 的实际执行过程。打开报告时，可以回到生成它的那次运行，核对输入文件、代码和图表。

[下载 v3.3.0](https://github.com/zhyzhaogit/omics-assistant/releases/tag/v3.3.0) · [36 秒操作演示](#操作演示) · [快速启动](#快速启动) · [升级已有部署](DETAILS.md#moving-to-v3) · [评测与复现](docs/benchmark-tables.md)

![工作台示例：左侧为分析对话，中间预览生存曲线，右侧可查看分析步骤和结果文件](docs/assets/workbench-preview.png)

## 从研究问题到可复核的报告

- **核对实验设计**　在项目对话中添加文件，或用课题向导确认分组、配对关系和批次。
- **选择分析方法**　在「技能」中用中英文搜索 93 份指南，查看输入要求、版本和参考文献。也可以让助手按问题查找。
- **按固定步骤分析**　在「方案」中选择分阶段工作流，查看每一步的执行记录和输出。
- **复核或分享结论**　从回复打开对应报告，核对代码、图表和签核记录，导出卷宗或分享可撤销的只读快照。

**v3.3.0 的变化**　新项目首页可直接上传文件，或用 6 个样本的内置示例试跑。选择「先编辑问题」可核对附件、修改问题，点击发送后开始分析。[评测数据](docs/benchmark-tables.md) · [公开实验数据复现](docs/public-growth-deck.md) · [发布说明](https://github.com/zhyzhaogit/omics-assistant/releases/tag/v3.3.0)

## 快速启动

首次安装需要 Docker、Compose 插件和网络连接。下载 [完整工作台 ZIP](https://github.com/zhyzhaogit/omics-assistant/releases/download/v3.3.0/omics-assistant-v3.3.0.zip)，解压后进入包含 [docker-compose.yml](docker-compose.yml) 的目录。wheel 和 Python 源码包供单独安装服务模块使用。

> **已有部署？** 默认项目名 `omics-assistant` 会复用同名服务和数据卷。升级前请停止写入，一并备份数据库卷和工作区卷，包括数据库旁的 `.inputs` 目录。另开试用实例时，请在新副本的 `.env` 中同时设置独立项目名和空闲端口，例如 `COMPOSE_PROJECT_NAME=omics-trial`、`BIOMNI_DEV_PORT=18012`。

### 1. 配置账号和模型

```bash
cp -n .env.example .env
```

编辑本机的 `.env`，保留 `BIOMNI_AUTH_MODE=local`。密码和密钥请保存在本机。研究上下文可能会发送到你配置的模型服务商。

- **登录账号**　设置 `BIOMNI_LOCAL_USERNAME` 和非空的 `BIOMNI_LOCAL_PASSWORD`。模板默认开放注册，个人使用可设置 `BIOMNI_ALLOW_REGISTER=false`。
  - **v3.3.0 发行包**　预设账号的用户名、邮箱和密码，以及注册用户的用户名，请使用 ASCII 字符，避免登录时出现 HTTP 500。
  - **从 `main` 构建**　支持中文等非 ASCII 字符。登录时请原样输入凭据，包括空格和特殊字符。
- **模型**　在[配置模板](.env.example)中选一组支持工具调用的模型配置，填写 `BIOMNI_SOURCE`、`BIOMNI_LLM_MODEL` 和对应凭据。
- **OpenAI 兼容接口**　设置 `BIOMNI_SOURCE=Custom`，填写 `BIOMNI_CUSTOM_BASE_URL` 和 `BIOMNI_CUSTOM_API_KEY`。

默认提供基础 R 环境。需要预装 DESeq2、edgeR 和 limma 时，在构建前设置 `BIOMNI_EXECUTOR_R_DOCKERFILE=docker/standalone/Dockerfile.executor-r-omics`。

### 2. 启动工作台

```bash
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml up --build -d
docker compose -f docker-compose.yml ps
```

等待 5 个服务都显示 `healthy`，打开 [本地工作台](http://127.0.0.1:18002/app/) 登录。[健康检查](http://127.0.0.1:18002/health) 应返回 `{"status":"ok","service":"omics-assistant-api"}`。如已修改端口，请同步替换链接中的 `18002`。

## 操作演示

从上传两份 CSV 到打开图表、查看报告并导出 ZIP。以下画面来自 v3.2.0 的真实浏览器操作，已压缩等待时间。

![36 秒操作演示：上传文件、检查样本、查看总计数和分组柱状图、导出卷宗](docs/assets/workbench-demo.gif)

### 自己试一遍

在项目首页选择「先编辑问题」，系统会在新任务中附上 [counts.csv](examples/rna_seq_mini/counts.csv) 和 [metadata.csv](examples/rna_seq_mini/metadata.csv)。将预填问题替换为下面的内容并发送。

> 请用 Python 读取 counts.csv 和 metadata.csv，核对样本 ID 是否一一对应。报告基因数、样本数、重复或缺失的 ID，并按 condition 统计样本数。

**预期结果**　20 个基因，6 个样本，`control` 和 `treated` 各 3 个。两个文件中的样本 ID 一一对应，无重复或缺失。展开执行记录，核对代码读入的文件和计算结果。

要复现动图中的图表，可直接用下面的问题。点击生成的文件名预览结果，再点回复下方的「审查」打开报告和导出卷宗。

> 请用 Python 核对两份文件的样本 ID 和分组，统计每个样本的总计数。导出 totals.csv（sample、condition、total）和按组着色的柱状图 totals.png，简要说明结果。

对照原表逐列求和，`ctrl_1` 应为 **26,105**，`treat_1` 应为 **28,840**。这里统计的是示例中 20 个基因的原始计数之和。

如果能登录但无法得到回复，请检查模型名称、凭据及运行时容器到模型接口的网络连接。

## 日常使用

- **附件与重试**　从项目首页添加附件会新建任务。同名文件默认保留原件。重试会恢复原消息的输入、研究设计和前序对话。若原件有变化，请选取当前文件发起新分析。
- **方法与限制**　批量 RNA 方案在相同的两个独立组上使用 `log2(CPM + 1)`，Python 做双侧 Welch t 检验，R 做等方差双样本 t 检验，分别对全部特征做 BH 校正。每组仅 2 个样本时，合成实验中的共识灵敏度从 18.0% 降至 1.9%。[方法说明](DETAILS.md#protocol-methods) · [实验设计与局限](docs/skill-validation.md)
- **运行证据**　卷宗记录实际读取的指南和资源摘要。SHA-256 可校验归档文件与清单的一致性。哪些计算可以独立复核，见[回放范围](DETAILS.md#run-evidence)。
- **停止服务**　在同一目录运行 `docker compose -f docker-compose.yml stop`。数据库、工作区、项目软件包和执行器状态均保存在命名卷中，删除卷会清空相应数据。

## 项目来源与许可

v3 的 Python 发行包名为 `omics-assistant`，导入名为 `omics_assistant`。运行时源码迁至 `services/agent_runtime/`，Compose 服务名沿用 `biomni-runtime`。保留已有 `BIOMNI_*` 配置键、Cookie 和项目 ID。独立部署使用上传文件，不自动下载数据湖。v3 发行范围排除旧版 Biomni 包、环境脚本及上游技能库。

组学助手是独立维护的项目，源自基于斯坦福 [Biomni](https://github.com/snap-stanford/Biomni) 构建的工作台。v3 可独立运行，无需安装 Biomni。模型接入和 cBioPortal 客户端改编自上游代码，保留 Biomni Team 的署名。详见 [Apache-2.0 许可证](LICENSE)、[来源与修改声明](NOTICE)及[数据和第三方使用条款](license_info.md)。

[旧版 92 个技能入口的逐项映射](docs/skill-coverage.tsv) · [架构与迁移](DETAILS.md) · [设计规范](DESIGN.md) · [贡献指南](CONTRIBUTING.md)

## 反馈

普通故障和功能建议可通过 [GitHub Issues](https://github.com/zhyzhaogit/omics-assistant/issues/new/choose) 提交。安全漏洞或疑似数据泄露请按 [SECURITY.md](SECURITY.md) 私下报告。请勿公开漏洞细节、凭据、会话 Cookie、分享链接或患者信息。
