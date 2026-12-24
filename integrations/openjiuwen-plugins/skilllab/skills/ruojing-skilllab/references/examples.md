# 发票核对示例

两次独立任务都漏掉币种，第三次因服务中断而失败。将第三次记作环境故障。前两次可提出一个待测假设，即抽取金额时缺少币种核对步骤。

## 候选草稿

**触发**　将发票中的应付金额转换为结构化记录时。

**操作**　分别读取总额、币种和发票编号，用原文逐项复核。遇到多币种或无法唯一确认的符号时保留原文并请求核实。

**完成条件**　金额与编号都与原文相符，币种有来源。证据不足时不猜测也不提交。

## 输入与解释

将下列输入传给 `lab_compare`。每个检查值为 true、false 或表示未知的 null。若缺少配对条件或候选没有实际运行，分别将 `same_conditions` 或 `skill_used` 标为 false。重复试验用不同的 `repeat`。

```json
{
  "pairs": [
    {"task":"开发题-美元","same_conditions":true,"skill_used":true,
     "baseline":{"currency":false,"amount":true},"candidate":{"currency":true,"amount":true}},
    {"task":"留出题-欧元","same_conditions":true,"skill_used":true,
     "baseline":{"currency":false,"invoice_id":true},"candidate":{"currency":true,"invoice_id":false}},
    {"task":"留出题-符号不明","same_conditions":true,"skill_used":false,
     "baseline":{"abstain":true},"candidate":{"abstain":null}}
  ]
}
```

共 3 对，其中 2 对可比。两对的币种都有改善，欧元题的发票编号出现退化。第三对未证实候选被使用且结果缺失。保留原技能，修复编号检查后用新的留出题复测。

## 若境项目中的预算

以 Web 评测为例，若当前题集有 1 道开发题和 4 道留出题，每题每组各运行 1 次，共 10 个试次。若每个试次设 `max_requests=2`、`max_run_tokens=10000`、`timeout=180`，按试次汇总为 20 次请求和 100000 Token 的计划预算。项目题集以 `lab_candidates` 返回的 `evaluation_scope` 为准。服务商扣费以真实用量为准。预算耗尽、失败或中断时先看报告，不自动追加预算。
