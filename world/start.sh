#!/usr/bin/env bash
# Запуск мира: модель (llama.cpp) и пульт. Работает на Mac и Linux.
#   ./start.sh          настоящий мир
#   ./start.sh --demo   заглушка вместо модели, ничего не скачивает
#   ./start.sh check    проверить модель, ленты и песочницу, пока мир запущен
#   ./start.sh export   выгрузить одобренные примеры для LoRA
# Другая модель: MODEL=unsloth/Qwen3.5-9B-GGUF:Q4_K_M ./start.sh
# Модель, которая уже скачана: MODEL=/путь/к/модели.gguf ./start.sh
set -euo pipefail
cd "$(dirname "$0")"

MODEL="${MODEL:-unsloth/gemma-4-E4B-it-qat-GGUF:UD-Q4_K_XL}"
CONTEXT="${CONTEXT:-16384}"
PORT=8080

find_python() {
  for p in python3 python3.14 python3.13 python3.12 python3.11; do
    if command -v "$p" >/dev/null && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
      echo "$p"; return
    fi
  done
}
need() {  # что поставить через Homebrew
  if command -v brew >/dev/null; then echo "Ставлю $1"; brew install "$1"
  else echo "Нужен $1. Поставьте Homebrew (https://brew.sh) и запустите снова."; exit 1; fi
}

PYTHON="$(find_python)"
if [ -z "$PYTHON" ]; then need python@3.13; PYTHON="$(find_python)"; fi
[ -n "$PYTHON" ] || { echo "Python 3.11 или новее не нашёлся"; exit 1; }
case "${1:-}" in
  --demo) exec "$PYTHON" -m aiworld run "$@" ;;
  check|export) exec "$PYTHON" -m aiworld "$@" ;;
esac

command -v llama-server >/dev/null || need llama.cpp
mkdir -p data

if ! curl -sf "http://127.0.0.1:$PORT/health" >/dev/null; then
  if [ -f "$MODEL" ]; then SOURCE=(-m "$MODEL"); NOTE=""
  else
    case "$MODEL" in /*|./*|*.gguf) echo "Нет файла модели: $MODEL"; exit 1 ;; esac
    SOURCE=(-hf "$MODEL" --no-mmproj); NOTE=" В первый раз она скачивается, это несколько гигабайт."
  fi
  ARGS=("${SOURCE[@]}" --host 127.0.0.1 --port "$PORT" -c "$CONTEXT" -np 1 --cache-ram 1024 --jinja)
  # без этого Gemma перечитывает весь запрос заново на каждом шаге хода
  ARGS+=(--swa-full)
  ADAPTERS="$(ls lora/*.gguf 2>/dev/null | paste -sd, - || true)"
  if [ -n "$ADAPTERS" ]; then ARGS+=(--lora "$ADAPTERS" --lora-init-without-apply); fi
  llama-server "${ARGS[@]}" >data/model.log 2>&1 &
  SERVER=$!
  trap 'kill "$SERVER" 2>/dev/null || true' EXIT
  echo "Запускаю модель $MODEL.$NOTE Журнал: data/model.log"
  until curl -sf "http://127.0.0.1:$PORT/health" >/dev/null; do
    kill -0 "$SERVER" 2>/dev/null || { echo "Модель не запустилась:"; tail -20 data/model.log; exit 1; }
    sleep 3
  done
fi

# Mac засыпает и останавливает мир. Пока он идёт, сон отключён; крышку закрывать всё равно нельзя.
if command -v caffeinate >/dev/null; then caffeinate -i -w $$ & fi
"$PYTHON" -m aiworld run "$@"
