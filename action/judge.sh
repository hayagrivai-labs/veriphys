#!/usr/bin/env bash
# Installs VeriPhys, judges one candidate and writes the job summary.
# Exit codes are those of "veriphys run". Everything that fails before the verdict returns 3 or 4,
# because 1 means that a claim is contradicted.
set -euo pipefail

work=$(mktemp -d "$RUNNER_TEMP/veriphys.XXXXXX")
files="$work/files"
mkdir "$files"
# A later line with the same name replaces this one.
{ echo "verdict=ERROR"; echo "files=$files"; } >> "$GITHUB_OUTPUT"

stop() { # exit code, message
  echo "::error title=VeriPhys::$2"
  printf '### VeriPhys: ERROR\n\n%s\n' "$2" >> "$GITHUB_STEP_SUMMARY"
  exit "$1"
}

[ "$RUNNER_OS" = Linux ] || stop 3 "Candidates need a Linux runner with Docker."
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' ||
  stop 3 "Python 3.11 or newer is needed. Add actions/setup-python before this step."
python3 -m venv "$work/env" || stop 3 "The Python environment could not be created."
bin="$work/env/bin"
"$bin/python" -m pip install --quiet --disable-pip-version-check "$INSTALL" ||
  stop 3 "VeriPhys could not be installed."

# The output contains text from the contract. Keep the runner from reading commands in it.
token="veriphys-$RANDOM$RANDOM$RANDOM"
echo "::stop-commands::$token"
trap 'echo "::$token::"' EXIT
quit() { echo "::$token::"; trap - EXIT; stop "$@"; }

"$bin/veriphys" contract validate "$CONTRACT" || quit 4 "The contract is not valid. The log names the problem."
"$bin/veriphys" contract validate --json "$CONTRACT" > "$work/contract.json"
digest=$("$bin/python" -c 'import json, sys; print(json.load(open(sys.argv[1]))["contract_digest"])' "$work/contract.json")
if [ -n "$CONTRACT_DIGEST" ] && [ "$CONTRACT_DIGEST" != "$digest" ]; then
  quit 4 "The contract has changed. Its digest is $digest, which is not the expected one."
fi
"$bin/veriphys" plan "$CONTRACT" --out "$files/plan.json" || quit 4 "The contract gives no usable plan. The log names the problem."
"$bin/veriphys" runner build-image || quit 3 "The sandbox image could not be built. The log names the problem."

code=0
"$bin/veriphys" run "$CONTRACT" --plan "$files/plan.json" --candidate "$CANDIDATE" \
  --evidence "$files/run.vpe" --report "$files/report.html" || code=$?
if [ ! -f "$files/run.vpe" ]; then
  [ "$code" -ge 3 ] || code=3
  quit "$code" "There is no verdict. The log names the problem."
fi

"$bin/veriphys" report "$files/run.vpe" --format json --out "$work/report.json" > "$work/ignored" ||
  quit 3 "The report could not be read."
{ echo "evidence=$files/run.vpe"; echo "report=$files/report.html"; } >> "$GITHUB_OUTPUT"
"$bin/python" "$GITHUB_ACTION_PATH/summary.py" "$work/report.json" >> "$GITHUB_STEP_SUMMARY" ||
  quit 3 "The summary could not be written."
verdict=$("$bin/python" -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["overall_status"])' "$work/report.json")
echo "verdict=$verdict" >> "$GITHUB_OUTPUT"
exit "$code"
