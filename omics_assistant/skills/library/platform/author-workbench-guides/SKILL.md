---
name: author-workbench-guides
description: 为组学助手编写第一方文档技能，检查技能目录、独立命名和署名。Workbench guide authoring and catalog audit.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: platform
requirements: 自写草稿、覆盖表和同批目录清单，可在项目 Python 环境中离线核对
aliases: 技能编写,自写指南,文档技能,技能命名,技能署名,目录检查,技能清单,工作台指南,写技能,guide authoring,skill metadata,skill catalog,duplicate ID,frontmatter,attribution
---
# 本项目技能编写规范

先用一句话写出读者手上有什么材料、能回答哪一个问题、交付什么证据。将这个任务同覆盖表中最相邻的一项比较，写一个只应命中相邻项的反例。例如，核对目录身份与评估一次运行是否使用了该文档是两个问题。

## 核对文档身份

1. 取本项目覆盖表的 id、category、scope 和 acceptance。新 ID 用小写英文或数字组成的短词，以单个连字符分隔。在全部分类中查重，包括根目录散装文档的文件名。保留 custom: 命名空间给用户技能。
2. 逐字对齐「分类/ID/SKILL.md」的父目录、单行 name 和表内 ID。一级标题写读者能识别的中文任务名。description 写具体对象和动作，aliases 用半角逗号列自然表达，requirements 交代可读输入和环境。
3. 逐项确认作者、许可和来源。第一方原创稿记录 Omics Assistant original、Apache-2.0、版本和已完成的测试范围。引文保留原作者及标识。离线目录测试只证明目录层面的检查。
4. 用项目目录审计核对实际路径与文件摘要。发布清单还要求审核状态为 included，且路径与摘要匹配。目录可读取、来源已登记、任务效果已验证要分别记录。

## 交付与停止

交付一行身份记录及一条正向检索、一条相邻任务反例，附冲突路径。署名无依据、重复 ID 或审核未完成时，保留草稿并列缺项，停止发布判断。

## 核验示例

- 正例（假设草稿）　表中 platform / audit-notes 与 platform/audit-notes/SKILL.md、name 为 audit-notes 一致，全目录唯一且有原创署名。身份核对通过。
- 反例（假设草稿）　另有 verification/audit-notes/SKILL.md，即使标题不同，两个父目录同名，目录存在 ID 冲突。

## 一手出处

本仓库 services/skill_catalog.py 的 audit_catalog 与 _extract_skill_summary、scripts.build_skill_catalog 的 reviewed_guides 与 build_catalog、docs/skill-coverage.tsv。
