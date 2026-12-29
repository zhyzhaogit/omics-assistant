# 公开实验数据复现 · PlantGrowth 和 ToothGrowth

两题独立使用 [eval_holdout.py](../scripts/eval_holdout.py) 的 v1 CSV deck 和完整表评分器。[原有 12 道表格题](benchmark-tables.md)单独计分。这里的题面和真值公开，适合复核描述统计和文件交付，不能作为盲测证据。

## 本地实测

2026 年 12 月 29 日，在本地 v3.2.1（`2749515`）上每题首次运行一次。两题均通过结果、执行回执与方法检查。逐个审阅产出的 Python 脚本后，分别在新的 v3.2.1 Python 执行器容器中禁网重跑，只提供对应输入和脚本。两份 CSV 与首次归档逐字节一致。

| 输入 | 核对的统计量 | 本次归档和重跑 CSV 的 SHA-256 |
| --- | ---: | --- |
| PlantGrowth | 3 组 × 4 项 | `3facc2949fabe01e6c17fd46efe77c69ceb1b65e13c9e322b20b74ee4b80fbaa` |
| ToothGrowth | 6 组 × 4 项 | `4f905eab05584f4ceeeb7605e242a2b6f0a13506ef4614ce72f6924c4376bccf` |

上表摘要用于核对同一脚本的重跑结果。重新请求模型生成脚本时，输出行序、小数位数和换行符可能变化，评分以表格内容为准。

## 离线生成

在仓库根目录执行，默认使用普通 Compose 安装已有的本机镜像 `omics-assistant-executor-r-base:latest`。要指定发行版，在生成命令末尾追加 `--image omics-assistant-executor-r-base:v3.2.1`。镜像标签仅用于选择本地镜像，数据版本由两份 CSV 的固定 SHA-256 确认，任一不符即停止生成。每份 CSV 由一次性、禁网、禁止拉取镜像的 Rscript 进程输出。生成器核对脚本中的 CSV SHA-256，再用 Python 标准库独立分组和复算，与固定的 R 真值逐格核对。目标文件使用独占创建，重复生成时另选文件名。deck 内嵌原始 CSV，仅存放在忽略目录。

```bash
mkdir -p .runtime/p1-executor
deck=.runtime/p1-executor/public-growth-v1.json
BIOMNI_FUSION_DB_PATH='' PYTHONDONTWRITEBYTECODE=1 TMPDIR="$PWD/.runtime/p1-executor" \
  .venv/bin/python scripts/build_public_deck.py --deck "$deck"
```

生成器打印 deck SHA-256。本版固定值为 `5fa68a00b27ba79e7636c79b53490633ed926721b28e61ef76099d72b51f3a3d`。

## 来源与真值

来源可在镜像内查阅 `help("PlantGrowth", package="datasets")` 和 `help("ToothGrowth", package="datasets")`。

- PlantGrowth 记录 30 个植物干重观测，按 group 汇总 weight。R 帮助页列出 Dobson, A. J. (1983), *An Introduction to Statistical Modelling*, Chapman and Hall，例子参见表 7.4。
- ToothGrowth 记录 60 只豚鼠的成牙本质细胞长度，按 supp 和 dose（mg/day）联合汇总 len。OJ 为橙汁，VC 为抗坏血酸。R 帮助页列出 Bliss, C. I. (1952), *The Statistics of Bioassay*, Academic Press，并引用 Crampton (1947), DOI 10.1093/jn/33.5.491。

输入为数据集名加 `.csv`，输出分别为 `PlantGrowth_summary.csv` 和 `ToothGrowth_summary.csv`。每组一行，group 为唯一字符串键。使用全部观测，sd 分母为 n−1。下表展示值保留至多 9 位小数，脚本保存更高精度。

| group | n | mean | sd | median |
|---|---:|---:|---:|---:|
| ctrl | 10 | 5.032 | 0.583091378 | 5.155 |
| trt1 | 10 | 4.661 | 0.793675696 | 4.55 |
| trt2 | 10 | 5.526 | 0.442573283 | 5.435 |
| OJ_0.5 | 10 | 13.23 | 4.459708511 | 12.25 |
| OJ_1 | 10 | 22.70 | 3.910953280 | 23.45 |
| OJ_2 | 10 | 26.06 | 2.655058066 | 25.95 |
| VC_0.5 | 10 | 7.98 | 2.746634304 | 7.15 |
| VC_1 | 10 | 16.77 | 2.515308684 | 16.50 |
| VC_2 | 10 | 26.14 | 4.797730945 | 25.95 |

复算固定真值可执行以下命令。

```bash
docker run --rm --network none --pull=never --entrypoint Rscript omics-assistant-executor-r-base:latest --vanilla -e '
f <- function(x) c(n=length(x), mean=mean(x), sd=sd(x), median=median(x))
print(aggregate(weight ~ group, datasets::PlantGrowth, f), digits=14)
print(aggregate(len ~ supp + dose, datasets::ToothGrowth, f), digits=14)'
```

## 升级后 live 验收

将 candidate 设为允许注册的隔离实例地址，沿用上面的 deck 变量。每题单次运行，评分卡使用新文件名。

```bash
BIOMNI_FUSION_DB_PATH='' PYTHONDONTWRITEBYTECODE=1 TMPDIR="$PWD/.runtime/p1-executor" \
  .venv/bin/python scripts/eval_holdout.py --base-url "${candidate:?请设置隔离实例地址}" \
  --deck "$deck" --sha256 5fa68a00b27ba79e7636c79b53490633ed926721b28e61ef76099d72b51f3a3d \
  --json-out .runtime/p1-executor/public-growth-live.json
```

验收要求两题均通过。每题须交付唯一同名且带 SHA-256 的产物，行列可重排，列名和组键精确匹配，数值绝对误差至多 1e-6。使用总体标准差、合并剂量、漏组或重复组均应失败。
