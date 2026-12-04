# 10 提交前核对清单

## A. 结构（人工，30 秒）

- [ ] 四个二级标题齐全：背景 / 相关工作 / 研究空白 / 贡献
- [ ] 背景最后一句能引出相关工作第一句
- [ ] 相关工作最后一句能引出空白
- [ ] 空白最后一句能引出贡献
- [ ] 贡献每一条都能在空白里找到对应

## B. 证据（机器，跑脚本）

- [ ] `outline_build.py` → exit 0
- [ ] `cite_bind.py` → exit 0，`coverage` 四段均 ≥ 0.6
- [ ] `guard_check.py` → exit 0（error = 0）
- [ ] `render_output.py` → exit 0，`_unmapped` 为空
- [ ] `frontmatter_check.py` → exit 0

## C. 引用（机器 + 人工）

- [ ] 正文每个引用都在 `refs` 里（`FABRICATED_REF = 0`）
- [ ] 每条引用都能回到 `R###` → `source_id` → 文件
- [ ] 元数据缺失项已写入 `uncertainty`
- [ ] 附录只列正文用到的文献
- [ ] 没有编造 DOI / 卷期 / 页码

## D. 数字（机器）

- [ ] `NUM_NOT_IN_SOURCE = 0`
- [ ] 数字与单位、有效位、区间、P 值、样本量均与原文一致
- [ ] 百分比与绝对值的换算没算错（若做了换算，进 `changes`）

## E. 逻辑（人工）

- [ ] 没有"近年来广受关注"式空转（`BACKGROUND_BOILERPLATE = 0`）
- [ ] 相关工作有分组标题与比较句（`CHRONOLOGICAL_LIST = 0`）
- [ ] 空白句能指着一句 `U###` 说"因为它做不到"
- [ ] 没有把 `may/suggest` 写成 `prove/demonstrate`
- [ ] 没有把未来工作写成已完成
- [ ] 贡献没有绝对化表述（`CONTRIB_OVERCLAIM = 0`）

## F. 契约（机器）

- [ ] `result.json` 含 `case_id`
- [ ] `result.json` 含全部 `output_contract` 字段
- [ ] `status` 与实际情况一致（有 error 不得写 `ok`）
- [ ] `limits[]` 非空（当 `status != ok`）
- [ ] `canonical.json` 的 `sources` 含 sha256

## G. 诚实性（最重要）

- [ ] 没有声称"已通过官方固定案例"——本地只跑过合成材料
- [ ] 没有把合成测试当成正式结果
- [ ] 没有根据测试数量宣称质量增益
- [ ] 工具缺失如实写 `missing`，不假装跑过
- [ ] 未上传、未提交、未创建 Attempt（除用户明确授权）

## H. 交付物完整性

- [ ] `SKILL.md` frontmatter 合法（`name` kebab-case、`description` 含触发词）
- [ ] `references/` 与 `SKILL.md` 引用的文件名一致
- [ ] 脚本在无第三方库环境下能跑（只依赖 stdlib）
- [ ] 文件数 ≤ 50、单文件 ≤ 500KB、总计 ≤ 2MB、无符号链接
- [ ] 不含任何绝对路径（盘符开头的路径、用户主目录路径、本地文件 URL 前缀）
- [ ] 不含 Token / Cookie / Authorization
