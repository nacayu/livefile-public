# 贡献指南

感谢你愿意改进 Livefile。本文说明提交改动的流程和本地验证方式。

## 提交流程

1. 从 `main` 创建主题分支（例如 `feat/...`、`fix/...`），不要直接在 `main` 上提交。
2. 保持改动聚焦：一个 PR 只做一件事，避免无关重构或纯格式改动。
3. 行为变更请补充或更新测试。
4. 提交 PR 前在本地跑通「本地验证」中的命令。
5. 使用 PR 模板填写动机、改动内容和验证方式。

## 分支保护与合并

- `main` 为受保护分支，禁止直接 push。
- 所有改动必须通过 Pull Request 合入。
- 分支保护要求通过 PR 合入，但不要求额外审批人数；当前只有 repository owner（`@<repository-owner>`）有写入权限，可自行合并。
- 未配置 `CODEOWNERS` 审批门；如果增加写入者，应重新检查保护规则。合并方式优先使用 Squash merge。

## 本地验证

```bash
python3 -m pytest -q tests
node tests/test_reader_ui.js
python3 -m py_compile server.py
```

以上命令对应仓库现有的测试与脚本；若测试布局发生变化，以仓库实际脚本为准。

## Commit 信息

使用简短的祈使句标题（例如 `fix: handle empty catalog`），必要时在正文引用相关 issue。
