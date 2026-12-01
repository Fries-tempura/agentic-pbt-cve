# PBT-Bench 数据来源

- 上游仓库：`https://github.com/ElliotXinqiWang/PBTbench`
- 上游 commit：`30f586d991d87421ea761b04debb2d8260abbc9d`
- 上游提交时间：`2026-09-29T10:41:37-07:00`
- 本地保存时间：`2026-11-28`
- 论文：*PBT-Bench: Benchmarking AI Agents on Property-Based Testing*

本地保存了评测所需的问题数据（`libraries/`）、canonical problem 清单、
bug 元数据和许可证。没有保存论文实验轨迹、上游 `vendor/`、评测 harness 或
PyPI 库的完整站点包；运行时按 `problem.yaml` 中的 `library` 和
`library_version` 安装对应版本。

许可：

- `libraries/**` 中的问题元数据、文档、patch、参考测试：CC-BY-4.0。
- `libraries/msgpack/problems/MSGP-001/lib/` 下的第三方源码：保留上游许可。
- 上游 harness 代码：MIT；本地只保存了问题数据，没有复制 harness。

注意：

1. `bug_*.patch` 和 `ground_truth/` 是标准答案，运行 agent 时必须从 workspace 中移除。
2. 不应向被测 agent 暴露本文件的 `libraries/` 目录，也不应提供网络或 git 历史。
3. `docs/` 是 agent 的行为 oracle；不能把 `problem.yaml` 中的 bug 描述提供给 agent。
