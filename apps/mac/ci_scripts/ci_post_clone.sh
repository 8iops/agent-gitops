#!/bin/bash
# Xcode Cloud runs this after it clones the repository. It has Xcode but no Rust.
set -euo pipefail
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain none
export PATH="$HOME/.cargo/bin:$PATH"
(cd "$CI_PRIMARY_REPOSITORY_PATH/cli/8i" && rustup toolchain install)
"$CI_PRIMARY_REPOSITORY_PATH/apps/mac/helpers.sh"
