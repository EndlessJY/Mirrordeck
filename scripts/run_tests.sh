#!/bin/zsh
set -euo pipefail
cd "${0:A:h}/.."

export PYTHONDONTWRITEBYTECODE=1

brew_prefix="${HOMEBREW_PREFIX:-$(command -v brew >/dev/null 2>&1 && brew --prefix || echo /opt/homebrew)}"
python="${PYTHON_BIN:-}"
if [[ -z "$python" ]]; then
  for candidate in \
    "$brew_prefix/opt/python@3.13/bin/python3.13" \
    "$brew_prefix/bin/python3" \
    /opt/homebrew/opt/python@3.13/bin/python3.13 \
    /opt/homebrew/bin/python3 \
    "$(command -v python3 || true)" \
    /usr/bin/python3; do
    if [[ -n "$candidate" && -x "$candidate" ]]; then
      python="$candidate"
      break
    fi
  done
fi
[[ -n "$python" && -x "$python" ]] || {
  echo "缺少 Python，请安装 python3 或设置 PYTHON_BIN" >&2
  exit 1
}

echo "==> [1/2] Python 单元测试 ($("$python" --version))"
"$python" -B -m unittest discover -s tests -p 'test_*.py' -v

echo "==> [2/2] Swift 单元测试 (UpdateChecker)"
swift_test_dir="$(mktemp -d)"
trap 'rm -rf "$swift_test_dir"' EXIT

/usr/bin/swiftc -parse-as-library -swift-version 5 \
  -framework SwiftUI -framework AppKit -framework CryptoKit \
  native/UpdateChecker.swift tests/update_checker_test.swift \
  -o "$swift_test_dir/update_checker_test" && "$swift_test_dir/update_checker_test"

echo "所有回归测试通过（Python / Swift）"
