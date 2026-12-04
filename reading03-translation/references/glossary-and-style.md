# 术语表格式与语体规则

## 一、术语表格式

```json
{
  "source_file": "paper.pdf",
  "terms": [
    {"src": "diffusion model", "tgt": "扩散模型", "locked": true, "occurrences": 23},
    {"src": "Controllable Image Augmentation", "tgt": "可控图像增强", "locked": true},
    {"src": "CIA", "tgt": "CIA", "locked": true, "note": "缩写保留，首次出现写全称（CIA）"},
    {"src": "mAP", "tgt": "mAP", "locked": true, "note": "指标名不翻译"}
  ]
}
```

| 字段 | 说明 |
|---|---|
| `src` | 原文术语，小写匹配（校验时忽略大小写） |
| `tgt` | 锁定译名；空字符串表示"尚未定译" |
| `locked` | `true` 时校验器强制每段出现该译名 |
| `occurrences` | 出现次数，用于判断是否值得锁定 |
| `note` | 缩写规则、首现写法等 |

## 二、什么该锁、什么不该锁

该锁：

- 领域术语（`diffusion model`、`object detection`）；
- 缩写与全称（`CIA` ↔ `Controllable Image Augmentation`）；
- 指标与变量名（`mAP`、`FID`、`DS`）——**不翻译，原样保留**；
- 同一概念的多种写法，指向同一译名。

不该锁：

- 普通词组（`Based Augmentation` 这类被标题切错的短语、`In this Section` 这类连接语）；
- 出现一次的偶然搭配；
- 不同章节含义不同的词——分条写，加 `note` 说明语境。

## 三、语体规则

1. **不加强结论**：`may / can / could / suggest / indicate / appear` → "可能 / 可以 / 提示 / 表明 / 看似"。
2. **不弱化结论**：`demonstrate / show / confirm` → "表明 / 显示 / 证实"，不要降级成"或许"。
3. **保留否定与限定**：`only / except / unless / at most / at least` 必须译出。
4. **被动语态**：中文可用"被"也可用无主句，但**施事不能丢**；原文没说是谁做的，译文也不能加。
5. **术语首现**：中文译名 +（英文原词/缩写），之后只用译名或缩写。
6. **不译项**：公式本体、变量名、指标名、参考文献条目、代码标识符。

## 四、否定与限定对照（机检用）

| 英文线索 | 中文必须出现 |
|---|---|
| not / no / never / none | 不 / 无 / 没有 / 从不 |
| neither / nor | 既不…也不 |
| without | 不含 / 没有 |
| cannot / fail to | 无法 / 不能 / 未能 |
| lack / absent | 缺乏 / 缺失 |
| only | 仅 / 只 |
| except / excluding | 除…外 / 不含 |

校验器只检查"有没有否定词"，**不检查否定作用域**——`not all A are B` 与 `all A are not B` 在词面上都能过。作用域仍需人读。

## 五、限定强度对照（机检用）

| 原文 | 可以译 | 禁止译 |
|---|---|---|
| may / might / could | 可能、也许 | 一定、必然、证明 |
| suggest / indicate | 提示、表明 | 证实、确凿证明 |
| appear / seem | 看似、似乎 | 显然 |
| likely / probably | 很可能 | 必然 |
| can | 可以、能够 | 一定会 |

## 六、术语一致性检查的边界

校验器做的是：`src` 出现 → 译文必须含 `tgt`；同一 `src` 不得对应两个 `tgt`。

它**不能**发现：

- 译文用了同义词但没在术语表里登记（例如术语表只有 `diffusion model`，译文把 `generative model` 也译成"扩散模型"）；
- 术语表本身译错；
- 术语在特定语境下应当变译。

所以术语表要人工过一遍，机检只是防止"写着写着就忘了"。
