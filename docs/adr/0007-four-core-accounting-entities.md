---
status: accepted
---

# 使用四个核心记账实体，以交易关系表达更正历史

核心数据模型收敛为 PORTFOLIO、ACCOUNT、JOURNAL_TRANSACTION、POSTING，不再建立独立账目和版本实体。通过根交易、冲正及替换关系保存完整历史；业务引用根交易关联整组账务，引用具体 transaction/posting 关联精确事实，减少调用方必须理解的身份与版本层次。

预留、批次分配和必要的完整性支持数据按实际能力保留辅助存储，不将 SDK 物理表总数强制限制为四张。唯一的结构与关联规则来源是 `docs/ledger-data-model.md`；旧历史、来源幂等及排序结果在迁移时保留，Q11 提交一致性已记录在 [ADR 0009](0009-preview-submission-consistency.md)。
