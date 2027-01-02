#!/bin/bash
# The same checks run on every provider. Harbor reads the result from reward.txt.
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
set -euo pipefail
test "$(id -u)" != 0
cd "$(mktemp -d /workspace/check.XXXX)"
trap 'rm -rf "$PWD"' EXIT
git init -q .
printf 'def price():\n    return 2\n\n\ndef total():\n    return price() * 3\n' > shop.py
printf 'from shop import total\n\n\ndef test_total():\n    assert total() == 6\n' > test_shop.py
printf 'module example.com/shop\n\ngo 1.25.0\n' > go.mod
printf 'package shop\n\nfunc Price() int { return 2 }\n\nfunc Total() int { return Price() * 3 }\n' > shop.go
printf 'package shop\n\nimport "testing"\n\nfunc TestTotal(t *testing.T) {\n\tif Total() != 6 {\n\t\tt.Fatal()\n\t}\n}\n' > shop_test.go
python -m pytest -q
go test ./...
/opt/lookup/bin/python /tests/lookup.py "$PWD"
echo 1 > /logs/verifier/reward.txt
