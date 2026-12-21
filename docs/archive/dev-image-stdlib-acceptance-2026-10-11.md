# 开发镜像 stdlib 自包含验收 — 2026-10-11

基线 `f610e54`，修复与测试提交 `dc660e9`。本轮仅修复三个开发执行镜像的标准库缺失，不重建外部完整
环境、不升级 Python/科学依赖、不改变模型提示词、执行器或科学门禁。
开发栈、portable 和 legacy 服务均未启动；测试只使用短时断网容器和合成数据。

## 根因与最小修复

现有预构建镜像使用 Conda-forge Python **3.11.13 / h9e4cc4f_0_cpython**，
包元数据记录了 `unittest`，但实际文件缺失。无挂载导入 Statsmodels 时，
NumPy 的 `numpy.testing` 抛出 `ModuleNotFoundError: No module named 'unittest'`。
开发 Compose 曾把宿主机 Python 3.12 `unittest` 借给 Python 3.11；这不是
可靠、可搬运的环境契约。本仓库没有构建外部完整基础镜像的配方。

- 增加一个薄层 `docker/Dockerfile.python-stdlib`，安装前核对既有 Python 的
  name/version/build，再下载同一个 Conda 包并检查固定 SHA256：
  `9979a7d4621049388892489267139f1aa629b10c26601ba5dce96afc2b1551d4`。
- 只向 `/opt/conda/envs/biomni` 执行 `--offline --no-deps --force-reinstall`。
  恢复完整 Python 包，不混用其他解释器源码；删除下载包与该包的解压缓存。
  [Conda 官方 install 文档](https://docs.conda.io/projects/conda/en/latest/commands/install.html)
  说明这些标志分别约束网络、依赖变化与重装；不把它夸大成整个 Conda 无内部求解。
- 开发 Compose 给 executor、executor-r-base、runtime 使用独立
  `stdlib-py31113-v1` 标签，删除宿主 `unittest` 挂载，保留其余数据/代码/
  workspace/knowhow/持久证明卷及 Fusion 前端 dist 挂载。
- 原 `:latest` 镜像、Fusion 镜像、root legacy Compose、portable 和上游
  `biomni/` 均不修改。上游 DockerRunner 的旧挂载仍在；不能把开发镜像修复
  冒充生产或上游已经切换完成。

## 构建与复现

从仓库根目录执行；需要已有三个对应 `:latest` 父镜像。首次构建需联网下载
固定 Python 包，后续任务容器断网。以下命令只构建，不启动服务：

```bash
for image in executor executor-r-base runtime; do
  docker build --pull=false --build-arg BASE_IMAGE="local/biomni-$image:latest" \
    -t "local/biomni-$image:stdlib-py31113-v1" -f docker/Dockerfile.python-stdlib . || exit 1
done
```

本机 Compose 5.1.4 的 `compose build` 要求 buildx ≥0.17，但已安装 0.13.1；
因此使用实际验证成功的 `docker build`，没有升级宿主工具，也不声称
`compose build` 在当前机器可用。

验证镜像自身的导入，不挂载宿主标准库、源代码、真实数据或凭据：

```bash
for image in executor executor-r-base runtime; do
  docker run --rm --pull never --restart no --network none --read-only \
    --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges:true \
    --tmpfs /tmp:rw,size=128m -e PYTHONDONTWRITEBYTECODE=1 -e OPENBLAS_NUM_THREADS=1 \
    --entrypoint /opt/conda/envs/biomni/bin/python -i \
    "local/biomni-$image:stdlib-py31113-v1" - < scripts/acceptance/check_image_stdlib.py || exit 1
done
```

合成 RNA/连续数值矩阵任务将文件写入新测试目录，不读取真实输入。重复运行时
换一个新目录；脚本拒绝覆盖已有输出：

```bash
mkdir -p .runtime
OUT="$(mktemp -d "$PWD/.runtime/image-smoke-XXXXXX")"
docker run --rm --pull never --restart no --network none --read-only \
  --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges:true \
  --tmpfs /tmp:rw,size=128m -e PYTHONDONTWRITEBYTECODE=1 \
  -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=1 -e MPLCONFIGDIR=/tmp/mpl \
  --mount "type=bind,source=$OUT,target=/output" \
  --entrypoint /opt/conda/envs/biomni/bin/python -i \
  local/biomni-executor:stdlib-py31113-v1 - --output /output/results \
  < scripts/acceptance/check_image_stdlib.py
```

## 实际验证

- 修改前现有 Docker 回归 **7 passed**；新增契约 RED **4 failed**。
  最终配置/配方回归 **12 passed**。
- 三个新镜像均成功构建。断网、非 root、只读容器内 `unittest/mock`、
  NumPy testing、Statsmodels、PyDESeq2 导入成功；`unittest.__file__` 位于
  `/opt/conda/envs/biomni/lib/python3.11/unittest/__init__.py`，无宿主挂载。
- 每个父/新镜像逐项核对：**272 个 Conda 包**与 **574 个 Python distribution**
  的名称/版本/build 或名称/版本一致，入口/环境配置不变，没有修复包缓存残留。
  R 仍为 **3.6.3**；本轮未升级 R，也不代表该旧版本适用于所有组学任务。
- 合成 RNA：200 基因 × 8 样本（每组 4），PyDESeq2 跑通、结果 p 值范围和
  植入效应方向符合预期；规范化矩阵保持 gene × sample；生成 640×480 MA 图。
  200 基因的合成 smoke 出现离散度趋势未收敛后采用 mean trend 的库警告，
  记录保留，没有隐藏或当成真实科学验收。
- 非 RNA：两个连续强度特征仅做描述性均值/倍数汇总，倍数为 2 与 0.5，
  不输出 p/FDR；两次独立重跑的全部 **6 个文件 SHA256 相同**。
  对已有结果再次运行明确失败，六个文件哈希仍不变。
- 新 R 镜像的断网 base-R 汇总与 PNG 任务通过，产物非空。
  首次非 root 配置前，cap-drop ALL 的 root 无权写宿主用户目录；已改用
  宿主 UID/GID 重跑通过，未放宽目录权限。
- 离线领域 evaluator selftest **4 场景通过**；仅验证评分器，不是模型验收。

镜像身份（完整 SHA256 见本地 `image-environments.json`）：

| 开发镜像 | 原父 ID | 新 ID |
|---|---|---|
| executor | `574316e275b8` | `7b196a728910` |
| executor-r-base | `6d749bf11930` | `89fe5216ea98` |
| runtime | `94bdb3e95812` | `1f9d37fbc243` |

## 最终回归与边界

- 最终源码全量 Python：**1054 passed / 3 skipped / 1 live deselected**
  （112.56 秒）。跳过项为未安装 Playwright 和两个可选 Gradio 测试。
- 修改文件 Ruff、格式检查、compileall、diff-check、Compose 配置以及前端
  typecheck 通过。前端源码未变，未重复声称新的浏览器/界面验收。
  全仓 Ruff **147 项既有诊断**与前一版本逐项相同，无新增诊断。
- 独立只读源码复核 **SOURCE APPROVE**，无阻断问题；Ruff 与 AST/YAML 解析
  通过。当前验证环境没有 pyright/mypy 或可用原生 LSP，不声称运行过这些检查。
- 最终独立源码/文档复核 **APPROVE**，六个交付文件，未解决问题 0；批准
  仅限本轮开发镜像修复，不代表整体产品或生产上线批准。
- 原本地数据库文件哈希和五个原镜像标签的 ID 均未变化；七个项目/测试端口
  均空闲，Compose restart policy 全为 `no`，只有无关 beszel-agent 容器运行。
  AGENTS.md、预先存在的未跟踪 CLAUDE.md、原始数据与冻结验收结果未改动。

```bash
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest \
  tests/test_dev_image_stdlib.py tests/test_executor_docker.py tests/test_runtime_dockerfile.py -q
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q
.venv/bin/python scripts/eval_domain.py --selftest
```

证据保存在 `.runtime/image-stdlib-20261011/evidence/`，包括构建日志、
`image-environments.json`、`task-reproducibility.json`、`python-final.txt`、
`ruff-comparison.json` 和 `final-boundary.json`；运行日志、合成数据与镜像不入 Git。
本轮只证明开发镜像自带兼容标准库并能执行小任务；没有新的 AI/浏览器/
公开生物数据验收，旧冻结结果没有重算。外部完整基础镜像的从零构建与许可、
生产切换、多租户隔离和更广的科学能力仍是独立未完成事项。
