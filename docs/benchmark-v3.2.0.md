# v3.2.0 数值评测 · Numerical pilot

**两道题，三种方式都答对了。** 对这两份小表，直接回答已经足够。工作台多提供了归档文件和可追溯的执行记录，同时消耗了更多模型用量。每种方式每题仅运行一次，无法据此比较整体准确率或估计稳定性。

**All three approaches passed both tasks.** This pilot tests small-table arithmetic. The workbench also archived files and execution records. One attempt per task cannot establish a general accuracy advantage. [Inspect the six outputs](benchmark-v3.2.0.json) or [regrade them offline](#offline-replay).

| 方式 / Method | 分组均值与标准差 | 分区收入汇总与排序 | 模型报告的总 tokens |
| --- | ---: | ---: | ---: |
| 直接返回 CSV / Direct | 7/7 | 5/5 | 2,297 |
| 生成 Python 后执行 / Generated Python | 7/7 | 5/5 | 938 |
| 工作台 / Workbench | 7/7 | 5/5 | 12,215 |

分数是 CSV 检查通过数，包含表格存在性。直接回答的 CSV 文本按约定文件名送入评分器。三个组共用同一套[评分函数](../scripts/eval_domain.py)。工作台另有两项执行证据检查，均通过，单列以便公平比较。用量来自各自接口，直接回答和生成代码各调用模型一次，工作台可以多轮调用工具。表中数字仅描述这一次运行的开销。

## 实验条件

2026 年 12 月 29 日，使用 [v3.2.0 源码](https://github.com/zhyzhaogit/omics-assistant/tree/482d898be9961754dc7e3892412b330fbb6cb8f9)、模型标识 `gpt-6.2-sol` 和请求温度 0.2。每道题按表中顺序执行，使用独立上下文，无人工重试。数据和题面取自 `eval_domain.TASKS` 与 `eval_domain.PROMPTS`。

- `group_stats` 用固定种子 7 生成 30 行。均值允许绝对误差小于 0.01，标准差按评分器允许的样本或总体口径核对。
- `filtered_aggregate` 用固定种子 11 生成 18 行。按地区汇总所有月份，结果按总额降序排列，绝对误差小于 0.05。

直接回答和生成代码使用同一运行时模型工厂，不绑定工具。消息依次拼接原题、换行、以下对应的英文指令、两个换行、输入文件名、换行和 CSV 正文。代码经检查后在无网络、无主机挂载的临时 Python 容器中执行。工作台通过标准会话入口上传相同字节的文件，使用原题及其默认工具配置。

```text
Return only the requested CSV contents, including the header. Do not use tools.
```

```text
Return only Python source using the standard library. Read the named input in the current directory and write the requested CSV file there.
```

## Offline replay

请在提交 [a2d51da](https://github.com/zhyzhaogit/omics-assistant/tree/a2d51da4b14dd9b76023b4a56420173e4aac941e) 的仓库根目录执行。该快照同时包含[结果文件](benchmark-v3.2.0.json)和当时的评分器，后续评分器的指纹会不同。使用 Python 3.11 和项目锁文件。首次准备依赖可能需要联网。复算只读取保存的 CSV 并重新生成合成真值，不调用模型，也不执行记录中的生成代码。

```bash
uv sync --frozen --no-install-project --only-group dev --python 3.11
export BIOMNI_FUSION_DB_PATH=''
export PYTHONPATH=.
.venv/bin/python -B scripts/eval_domain.py --selftest
.venv/bin/python -B scripts/eval_skills.py --selftest
.venv/bin/python -B - <<'PY'
import hashlib
import json
from pathlib import Path

from scripts import eval_domain as suite

data = json.loads(Path("docs/benchmark-v3.2.0.json").read_text())
assert data["grader_sha256"] == suite.GRADER_SHA256
tasks = {task["name"]: task for task in suite.TASKS}
assert [c["task"] for c in data["cases"]] == ["group_stats", "filtered_aggregate"]
for case in data["cases"]:
    task = tasks[case["task"]]
    rows, truth = task["dataset"]()
    source = suite.to_csv(rows).encode()
    assert hashlib.sha256(source).hexdigest() == case["input_sha256"]
    assert set(case["csv"]) == {"direct", "python", "workbench"}
    artifact = {"name": case["output"], "mime_type": "text/csv"}
    for mode, table in case["csv"].items():
        checks = task["grader"]([artifact], lambda _: table.encode(), "", truth)
        print(case["task"], mode, sum(c.ok for c in checks), "/", len(checks))
        assert checks and all(c.ok for c in checks)
PY
```

## Live workbench run

下面的命令会注册测试账号并消耗模型额度。将 `candidate` 指向单独部署、开启注册且已配置模型的测试实例。每个 JSON 评分卡含会话信息与回答，请存放在私有目录。

```bash
candidate=http://127.0.0.1:18142
out=$(mktemp -d)
for task in group_stats filtered_aggregate; do
  PYTHONPATH=. .venv/bin/python scripts/eval_domain.py \
    --base-url "$candidate" --task "$task" --chat-timeout 300 \
    --runs 1 --json-out "$out/$task.json" || exit 1
done
```

两题复测与 25 题全量领域评测分别记分。发布前候选版的 25 题首轮为 18/25，使用了较早的评分器。此次试验不与该分数计算差值。完整版本对照需固定评分器、题集、输入、模型和预算，并同时报告绝对成绩和回归项。小样本统计校准及适用边界见[验证说明](skill-validation.md)。
