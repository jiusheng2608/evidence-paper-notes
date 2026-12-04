# 最小调用示例

**本目录所有内容均为自造示例，不是官方固定案例，也不是正式运行结果。**
示意输出仅用于说明接口与产物形态，禁止当作提交答案。

## 输入（example-input/）

| 文件 | 说明 |
|---|---|
| `case.json` | 模拟运行时输入，含 `case_id` 与 `output_contract` |
| `manuscript.md` | 2 条引用、编号乱序的短稿 |
| `refs.bib` | 2 条文献 |

## 调用

```bash
python3 scripts/citekit.py inspect --input examples/example-input
python3 scripts/citekit.py run --input examples/example-input --out demo-out
```

## 示意输出（example-output/）

`result.json` 与 `report.md` 的节选，已标注"示例"。
