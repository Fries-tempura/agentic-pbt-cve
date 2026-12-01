#!/bin/bash
# 复刻 run.py 的调用方式,有两处刻意偏离,见 dataset/EXPERIMENT.md:
#  1. < /dev/null  —— claude -p 在非 TTY 下会读 stdin,批量脚本的文件重定向
#     会被它当成 prompt 的一部分吞进去(曾污染 49 次运行)
#  2. bypassPermissions —— run.py 用 acceptEdits + Bash(python:*) 白名单,但 agent
#     常写 `cd DIR; bin/python ...` 这类复合命令,匹配不上而被静默拒绝,
#     整次运行作废却不报错。目录范围仍由 cwd 与 --add-dir 限定。
#  3. 第五个参数选 prompt 版本。默认 hypo 就是结构化 property-plan 版本;
#     旧版基线只保留在 experiments/hypo_baseline.md 供复现，不再作为默认入口。
#  4. AGENT=codex 是默认值;AGENT=claude 可切回旧行为。
WORKER="$1"; TARGET="$2"; VENV="$3"; EXTRA="$4"; CMD="${5:-hypo}"
ROOT=/Users/auderyliu/Documents/NTU/project/agentic-pbt-main
AGENT="${AGENT:-codex}"
[ -f "$ROOT/$CMD.md" ] || { echo "no prompt file $ROOT/$CMD.md" >&2; exit 1; }
mkdir -p "$ROOT/$WORKER/.claude/commands"
cp "$ROOT/$CMD.md" "$ROOT/$WORKER/.claude/commands/$CMD.md"
cp "$ROOT/property_plan_compiler.py" "$ROOT/$WORKER/compile_property_plan.py"
export VIRTUAL_ENV="$ROOT/$VENV"
export PATH="$ROOT/$VENV/bin:$PATH"
export PYTHON="$ROOT/$VENV/bin/python3"
unset PYTHONHOME
cd "$ROOT/$WORKER" || exit 1

if [ "$AGENT" = "codex" ]; then
  PROMPT="$ROOT/$WORKER/.codex_prompt.md"
  TARGET="$TARGET" perl -0pe 's/\$ARGUMENTS/$ENV{TARGET}/g' "$ROOT/$CMD.md" > "$PROMPT"
  printf '\n\nCurrent target: %s\n' "$TARGET" >> "$PROMPT"
  MODEL_ARGS=()
  [ -n "${CODEX_MODEL:-}" ] && MODEL_ARGS=(-m "$CODEX_MODEL")
  codex -a never exec --json --color never --skip-git-repo-check \
    -C "$ROOT/$WORKER" --sandbox workspace-write \
    --add-dir "$ROOT/$VENV" --add-dir "$EXTRA" \
    "${MODEL_ARGS[@]}" -o "$ROOT/$WORKER/codex_last_message.txt" - \
    < "$PROMPT" > "$ROOT/$WORKER/codex_events.jsonl" 2> "$ROOT/$WORKER/codex_err.txt"
  echo "exit=$? -> $ROOT/$WORKER/codex_last_message.txt"
else
  claude --output-format json -p "/$CMD $TARGET" \
    --allowedTools "Bash(python:*)" "Bash(pytest:*)" "Bash(python3:*)" \
       "Bash(*/bin/python:*)" "Bash(*/bin/pytest:*)" "Bash(ls:*)" "Bash(grep:*)" \
       "Edit(*.py)" "Edit(*.md)" "Edit(*.json)" "Write(*.py)" "Write(*.md)" "Write(*.json)" \
       "Update(*.py)" "Update(*.md)" "Update(*.json)" "TodoWrite" "Todo" "WebFetch" \
    --add-dir "$ROOT/$VENV" --add-dir "$EXTRA" \
    --permission-mode bypassPermissions --model opus \
    < /dev/null > claude_result.json 2> claude_err.txt
  echo "exit=$? -> $ROOT/$WORKER/claude_result.json"
fi
