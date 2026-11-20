# 诊断语料

新增 `名字.rj`（或 `.rj.ts`）与同名 `名字.expected.json` 即新增测试，由 `tests/diagnostic-corpus.test.ts` 自动发现。

```json
{
  "ok": false,
  "diagnostics": [{ "code": "RJD2003", "severity": "error", "line": 2 }]
}
```

`ok` 和 `diagnostics` 必填。诊断只比较编码、严重级别及可选的 file/line/col，不比较消息或 hint 的措辞；允许恢复路径额外产生诊断。正例可以使用空诊断数组。

可选 `target` 为编译目标（默认 web）。`entryPoint` 默认 compile，也可为 format、assets（以空资产集校验 UE 依赖）、bots（编译后用 `rjc bots` 的无头试玩跑一个种子，覆盖 RJD5xxx）、output（手改生成物后重建）或 source-write（模拟格式化期间源码被修改）。后两者由 runner 分配临时目录，不把机器路径写入期望。

每个对外编码的每种严重级别都必须由实际执行并匹配的夹具覆盖，历史聚合码应额外按不同分支增加夹具。内部不变量不伪造用户输入，覆盖例外及原因必须写在 `src/diagnostics.ts`。真实模型失败应缩减成可复现样例后放入此目录；当前样例是确定性的回归输入，不代表模型修复率测量。
