# Dataset 目录说明

本目录现在分成两部分：

1. `pbt_bench/`：新的主评测数据集，文档驱动的 Python 语义缺陷 benchmark。
2. 根目录下的 CSV/Markdown/Python 文件：旧 CVE 实验及其运行记录。

旧 CVE 数据已经删除；这里保留的是已经跑出来的测试记录和解释这些记录所需的少量
分析脚本。不要删除这些记录来“清理”目录。

## 新数据集：`pbt_bench/`

| 路径 | 内容 |
|---|---|
| `pbt_bench/README.md` | PBT-Bench 上游说明，包括任务定义、运行方式和已知问题。 |
| `pbt_bench/DATASHEET.md` | 数据卡：构造方法、规模、标注、许可和使用限制。 |
| `pbt_bench/CANARY.md` | 训练语料去污染 canary 说明。 |
| `pbt_bench/LICENSE` | 代码、数据和第三方库的分许可总说明。 |
| `pbt_bench/LICENSE-DATA` | 问题元数据、补丁、文档节选和参考测试的 CC-BY-4.0 许可。 |
| `pbt_bench/LICENSE-MIT` | PBT-Bench harness 与脚本的 MIT 许可。 |
| `pbt_bench/problem_list_100.txt` | 100 个 canonical problem 的 ID 清单。 |
| `pbt_bench/bug_metadata.csv` | 每个 bug 的库、问题 ID、难度和描述；也包含已退役问题。 |
| `pbt_bench/libraries/` | 40 个库、100 个问题目录，见下一节。 |

每个 `pbt_bench/libraries/<library>/problems/<id>/` 都是同一套结构：

| 路径 | 内容 |
|---|---|
| `problem.yaml` | 问题元数据：库版本、bug 列表、难度、触发条件、ground truth 策略。 |
| `docs/` | 自然语言 API 文档，agent 的唯一行为 oracle。 |
| `bug_N.patch` | 注入语义缺陷的 patch，只用于隐藏的 ground truth，不能给 agent 看。 |
| `existing_tests/` | 已有单元测试，如果存在，应在 buggy 版本上全部通过。 |
| `ground_truth/pbt_test.py` | 参考 Hypothesis 属性测试，用于验证问题可被稳定触发。 |
| `ground_truth/strategy_spec.md` | 部分问题附带的输入策略说明。 |

当前保存规模：40 个库、100 个问题、365 个 bug patch、100 份文档目录、65 份已有测试。
详细来源与版本见 `pbt_bench/PROVENANCE.md`。

## 旧 CVE 实验记录

| 文件 | 内容 |
|---|---|
| `EXPERIMENT.md` | 旧 CVE 实验的完整说明：样本筛选、实验设置、结果和逐样本分析。 |
| `CLASSIFICATION_B.md` | 对 oracle 类型和 85 次运行的分析，解释哪些样本为何命中或未命中。 |
| `archive/` | 早期 pilot 文档和已被后续结论推翻的中间记录。 |
| `table1_cve.csv` | 旧测试集定义，每个 CVE 一行。 |
| `table2_results.csv` | 每条 property 的运行结果。 |
| `table3_stability.csv` | 重复运行的稳定性和命中次数。 |
| `properties_all.csv` | 所有旧样本提取出的 property 汇总表。 |
| `properties_<package>.csv` | 按样本拆分的 property 记录。 |
| `properties_emlparser_routing_作废.csv` | 已作废的 eml-parser 路由样本记录，仅作历史留档。 |
| `hit_raw.csv` | 未人工修正的自动命中判定。 |
| `hit_overrides.csv` | 人工复核后的命中修正。 |

## 旧分析脚本

这些脚本用于解读上面的旧运行记录，不是新 PBT-Bench 流程的一部分：

| 文件 | 内容 |
|---|---|
| `aggregate.py` | 把同一样本的多轮运行合并成稳定性统计。 |
| `search_vs_reasoning.py` | 重放 agent 的测试，区分“Hypothesis 搜到的”和“读代码推出来的”。 |

以下旧 CVE 建集脚本已经删除，因为对应的 `dataset.csv`、`checkouts/` 和 `.cache/` 已不存在：
`build_dataset.py`、`build_gitlab.py`、`enrich_functions.py`、`materialize.py`、
`platform_scan.py`、`check_i3.py`。另外，只能依赖已删除 `dataset.csv` 的
`classify_hit.py` 和 `extract_properties.py` 也已删除；它们生成的
`hit_*.csv` 和 `properties_*.csv` 仍保留。
