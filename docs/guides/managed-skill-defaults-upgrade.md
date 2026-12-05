# 升级后选择受管技能

本指南适用于升级到包含[受管技能默认装配决策](../design/managed-skill-defaults-2026-12-05.md)的版本。先用 `mobe version --json` 核对用于启动受管会话的安装及 `packageVersion`，再对照该版本的发行说明确认是否包含此变化。

| Harness | 拆分前的默认受管技能 | 拆分后的默认受管技能 |
| --- | --- | --- |
| Claude Code、Pi | 包内所有带 `SKILL.md` 的技能目录，例如 `mobe-ops`、`comm-type`、`zen-mobe`、`stc`、`ste100` | `mobe-agent` |
| Codex | 沿用其现有能力 | 沿用其现有能力，无新增默认注入 |

如果继续使用新默认，或者已有显式条目的路径仍然有效，无需编辑配置。只有希望继续加载某份旧默认技能、且还未显式配置它时，才添加条目。升级不会把旧默认写进 home 或改写已存在的插件配置。以下示例适用于 Claude Code 和 Pi；Codex 按原有能力使用配置的 MCP，`kind: "skill"` 不会为它启用技能装配。

## 找到与启动版本匹配的技能包

从**用于启动会话的同一份 mobe 安装**取技能目录。对于源码启动，使用该 checkout 的 `src/mobe/skills/`；对于 wheel，使用该安装环境里 `mobe` 包下的 `skills/`。用项目以外的另一个 checkout 或另一套 Python 环境可能读到不同版本的技能。

用 `uv tool` 安装时，`uv tool dir` 给出工具环境根目录；`mobe` 环境的解释器通常在其下的 `mobe/bin/python`，Windows 为 `mobe\Scripts\python.exe`。若用别的虚拟环境安装，将下例的 `--python` 值替换为那个环境的解释器绝对路径。以下命令打印该环境的包版本与技能位置；使版本与对应的 `mobe version --json` 的 `packageVersion` 一致，并确认输出目录中目标技能确实有 `SKILL.md`。

```sh
uv run --no-project --python "/absolute/path/to/mobe-environment/bin/python" python -c "from importlib.metadata import version; from pathlib import Path; import mobe; print(version('mobe')); print(Path(mobe.__file__).resolve().parent / 'skills')"
```

升级后从新版安装取其仍随包分发的 `mobe-ops` 等旧技能。这样选回的是**当前安装所带的版本**，历史文本如需保留，请在升级前另存一份完整目录。

## 显式选回一份旧技能

1. 找到启动时使用的 mobe home，配置文件位于该 home 的 `plugins/plugins.json`（设了 `MOBE_HOME` 时即 `$MOBE_HOME/plugins/plugins.json`）。为相对路径方案创建 `plugins/skills/`，把上一步找到的整个 `mobe-ops` 目录复制到 `plugins/skills/mobe-ops/`，使其中直接包含 `SKILL.md`。整目录复制可保留技能引用的其他文件。
2. 若尚无 manifest，可按下例创建。若已有 manifest，保留 `"version": 1` 和其他条目，只将示例对象加入 `plugins` 数组；若已有同名条目，检查其用途并按需要编辑原条目。`name` 在整个 manifest 内必须唯一。

   ```json
   {
     "version": 1,
     "plugins": [
       {
         "name": "mobe-ops",
         "kind": "skill",
         "path": "skills/mobe-ops",
         "harnesses": ["claude", "pi"]
       }
     ]
   }
   ```

   `path` 指向含 `SKILL.md` 的目录。相对路径从 `plugins.json` 所在的 `plugins/` 目录解析，并且解析后的路径须留在该目录内。也可用上述匹配安装中现有技能目录的绝对路径，此时无需复制；安装移动后须重新核对。Windows 绝对路径中的反斜杠在 JSON 中写成 `\\`。如果只要一个 harness，`harnesses` 中只写 `"claude"` 或 `"pi"`。
3. 下次启动使用此插件装配路径的受管会话时，显式技能会在计划中追加到默认的 `mobe-agent`。检查启动是否接受配置，再在该会话确认旧技能可发现。路径存在、配置解析成功与 harness 实际加载分别验证。想撤销此次选择时，仅移除新增的那个条目；其余 manifest 条目照常使用。

如需选回其他旧技能，重复上述操作并使用该技能的目录名与唯一的条目名，例如 `ste100` 是目录名，其技能名称为 `asd-ste100`。技能说明不会增加 MCP 或 Pi 扩展暴露的工具，也不会改变现有审批与授权。
