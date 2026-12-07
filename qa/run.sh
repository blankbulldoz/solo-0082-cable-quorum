#!/usr/bin/env bash
# 合缆 r008 发布签字 · 日常一条命令：
#   1) 编译检查（.project-runtime.json 的 build_command）
#   2) 现有健康检查 python3 -m cablequorum.verify（11 个工作流，继续可用）
#   3) 新增独立签字套件 qa/release_check.py（真实 HTTP + 独立预言机 + 变异负控）
set -euo pipefail

cd "$(dirname "$0")/.."

echo "=================================================================="
echo "[1/3] 编译检查：python3 -m compileall -q cablequorum"
echo "=================================================================="
python3 -m compileall -q cablequorum
echo "compileall OK"

echo
echo "=================================================================="
echo "[2/3] 现有健康检查：python3 -m cablequorum.verify（11 个工作流）"
echo "=================================================================="
python3 -m cablequorum.verify

echo
echo "=================================================================="
echo "[3/3] 发布签字独立质量检查：python3 -I qa/release_check.py"
echo "=================================================================="
python3 -I qa/release_check.py "$@"
