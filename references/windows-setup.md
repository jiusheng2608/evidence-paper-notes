# 本地开发与提交准备（Windows）

## 1. 环境变量

`PLAYGROUND_API` 与 `PLAYGROUND_TOKEN` 已配置在**用户级**环境变量（User scope）中，新开的终端会自动继承；已经打开的终端（包括先启动的 Git Bash）不会，需要重开。

只检查存在性，**不要打印、复制或写入任何文件**：

```powershell
foreach ($n in 'PLAYGROUND_API','PLAYGROUND_TOKEN') {
  $v = [Environment]::GetEnvironmentVariable($n,'User')
  if ([string]::IsNullOrEmpty($v)) { "$n MISSING" } else { "$n SET" }
}
```

```bash
# Git Bash 等价写法
[ -n "$PLAYGROUND_TOKEN" ] && echo "PLAYGROUND_TOKEN SET" || echo "PLAYGROUND_TOKEN MISSING"
```

Token 不得出现在 `SKILL.md`、脚本、截图、shell 历史、Git 提交或 `GITHUB_URL.txt` 中。

## 2. 本地自检（不需要 token）

```bash
cd /path/to/evidence-paper-notes
python scripts/check_skill_package.py            # 文件数 / 大小 / UTF-8 / 符号链接 / frontmatter
python -m py_compile scripts/*.py                # 语法检查
```

结果校验器需要一份 `result.json` 才能跑，本地用临时目录构造测试样例：

```bash
python scripts/validate_result.py /tmp/t/ok.json --case /tmp/t/case.json --output-dir /tmp/t
echo $?   # 0 通过 / 1 校验失败 / 2 用法或读写错误
```

**只看退出码，不要只看输出文本。**

## 3. 提交目录结构

上传或复制到 `/app/submission` 的就是 `evidence-paper-notes` 这个文件夹本身：

```
evidence-paper-notes/
├── SKILL.md              # 必须在根目录
├── references/*.md
├── scripts/*.py
├── agents/openai.yaml
└── GITHUB_URL.txt        # 提交时才放，第一行 GitHub 链接
```

不要在外面再套一层父目录。

## 4. GITHUB_URL.txt

按赛题要求，提交目录根路径放 `GITHUB_URL.txt`：

```
https://github.com/<user>/<repo>/tree/main/evidence-paper-notes
```

如需指定具体文件，第二行写本提交目录内的相对路径。提交前用**未登录**浏览器打开一次确认可访问。当前包内的 `GITHUB_URL.txt` 已按此格式填写。

## 5. 平台侧约定

- Skill 安装路径：`/skills/weekly-skill`，因此自检命令是 `python /skills/weekly-skill/scripts/validate_result.py ...`；
- 输入 `/input/case.json`、`/input/task.md`，工作区 `/app/work`，交付 `/app/output`；
- 预算：64 次模型请求、900 秒、单次响应含推理 ≤16384 tokens；
- 资源限制：≤50 个 UTF-8 文本文件、单文件 ≤500 KB、总量 ≤2 MB、无符号链接。

赛题"用智能体打开"面板里的 `export` 与 `~/.claude/skills` 示例面向 Linux/Claude Code，不要原样抄到 Windows。
