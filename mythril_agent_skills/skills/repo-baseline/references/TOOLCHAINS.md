# Toolchain defaults per ecosystem

The recommendation for a repo that has **nothing yet** in that slot. When the
repo already uses a working tool, keep it (see the legacy table for the
exceptions). Versions move: before writing pinned versions, check the
installed toolchain or the package registry instead of relying on memory.

## Lint · format · types · tests

| Ecosystem | Lint | Format | Types | Tests | Pin / lock |
|---|---|---|---|---|---|
| Python | ruff (`ruff check`) | ruff (`ruff format`) | mypy or pyright / basedpyright | pytest | `requires-python` + `.python-version`; `uv.lock` (uv) / `poetry.lock` |
| JS / TS | ESLint 9+ flat config + typescript-eslint, **or** Biome for one fast tool | Prettier (with ESLint) or Biome | `tsc --noEmit` with `"strict": true` | Vitest (new / Vite), Jest (existing), Playwright (e2e) | `.nvmrc` or `engines.node` + `packageManager`; the lockfile of the package manager in use |
| Go | golangci-lint (v2 config) | gofmt / goimports | compiler + `go vet` | `go test ./... -race` | `go` + `toolchain` in go.mod; `go.sum` |
| Rust | `cargo clippy -- -D warnings` | `cargo fmt --check` | compiler | `cargo test` | `rust-toolchain.toml`; `Cargo.lock` for binaries |
| Kotlin / Android | Android Lint + detekt or ktlint | ktlint or Spotless (ktfmt) | compiler | JUnit 5 / kotest; instrumented tests for Android | Gradle wrapper, `gradle/libs.versions.toml`, JVM toolchain |
| Java | Checkstyle / PMD / Error Prone | Spotless (google-java-format / palantir) | compiler | JUnit 5 | Gradle or Maven wrapper; toolchain version |
| Swift / iOS | SwiftLint | SwiftFormat or swift-format | compiler | Swift Testing / XCTest | `.swift-version`, Xcode version in README / `.xcode-version`; `Package.resolved` |
| Dart / Flutter | `dart analyze` / `flutter analyze` with `flutter_lints` or `very_good_analysis` | `dart format --set-exit-if-changed` | analyzer | `flutter test` / `dart test` | `environment.sdk` in pubspec; `pubspec.lock` for apps; FVM `.fvmrc` |
| Ruby | RuboCop (or standardrb) | RuboCop | Sorbet / RBS (optional) | RSpec or Minitest | `.ruby-version`; `Gemfile.lock` |
| PHP | PHPStan or Psalm | PHP-CS-Fixer or Pint | PHPStan | PHPUnit or Pest | `composer.json` `require.php`; `composer.lock` |
| .NET | built-in analyzers + `TreatWarningsAsErrors` in `Directory.Build.props` | `dotnet format --verify-no-changes` | compiler | xUnit / NUnit | `global.json`; `packages.lock.json` |
| C / C++ | clang-tidy | clang-format | compiler warnings (`-Wall -Wextra -Werror`) | CTest + GoogleTest / Catch2 | CMake presets; vcpkg / conan lock |
| Shell | shellcheck | shfmt | — | bats (optional) | — |
| Terraform | tflint | `terraform fmt -check` | `terraform validate` | `terraform test` (optional) | `required_version`; `.terraform.lock.hcl` committed |
| Dockerfile | hadolint | — | — | — | pinned base image tags |
| Markdown / YAML | markdownlint-cli2, yamllint (optional) | Prettier (optional) | — | — | — |

## Legacy → modern

Report as `outdated`. Recommend migrating, but never force it: offer it as
its own fix item.

| Legacy | Modern | Notes |
|---|---|---|
| TSLint | ESLint + typescript-eslint | TSLint has been dead since 2019 |
| `.eslintrc*`, `package.json#eslintConfig` | `eslint.config.js` flat config | ESLint 9 dropped eslintrc by default; `npx @eslint/migrate-config .eslintrc.json` |
| JSHint / JSCS | ESLint | |
| flake8 + isort + black (+ pyupgrade…) | ruff (lint with `I`, `UP` rules + format) | one tool, much faster, compatible rules |
| `setup.py`-only packaging | `pyproject.toml` (PEP 621) | keep `setup.py` only for C-extension builds |
| `requirements.txt` without pins | uv / poetry lockfile, or pip-tools compiled pins | |
| nose / nose2 | pytest | |
| golint, gometalinter | golangci-lint / staticcheck | golint is archived |
| husky v4 (`package.json#husky`), husky ≤ 8 `husky.sh` sourcing | husky 9 plain scripts, or `.githooks/` + installer | |
| `jcenter()` | `mavenCentral()` | JCenter is read-only / shut down |
| Gradle Groovy without a version catalog | `libs.versions.toml` (and optionally Kotlin DSL) | nice-to-have |
| Travis CI | GitHub Actions / GitLab CI / whatever the team uses | check the old config still runs anywhere |
| `.cursorrules` | `AGENTS.md` (+ `.cursor/rules/`) | |
| Runtimes past EOL (scanner: `toolchain.*-eol`) | the current LTS | raise the floor in `requires-python` / `engines` / `.nvmrc` and in CI |

## .gitignore essentials

Merge these in, per detected stack. Never ignore lockfiles in apps. The
`github/gitignore` templates are a fine base. Keep local-only noise (editor
swap files, personal tools) as short as possible, since each developer can
also use `core.excludesFile`.

```gitignore
# --- secrets & local env ---
.env
.env.*
!.env.example
*.pem
*.key
CLAUDE.local.md

# --- OS / editors ---
.DS_Store
Thumbs.db
.idea/
*.swp
# .vscode/: ignore, or commit only shared files:
# .vscode/*
# !.vscode/settings.json
# !.vscode/extensions.json

# --- logs ---
*.log
```

| Stack | Add |
|---|---|
| Python | `__pycache__/`, `*.py[cod]`, `.venv/`, `venv/`, `*.egg-info/`, `dist/`, `build/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.coverage`, `htmlcov/` |
| Node | `node_modules/`, `dist/` (unless published from git), `coverage/`, `.next/`, `.turbo/`, `*.tsbuildinfo`, `npm-debug.log*` |
| Go | binaries of `cmd/*` (or `/bin/`), `coverage.out` |
| Rust | `target/` |
| Gradle / Android | `.gradle/`, `build/`, `local.properties`, `.cxx/`, `captures/`, `*.jks`, `*.keystore`, `.kotlin/` |
| Maven | `target/` |
| Xcode / Swift | `xcuserdata/`, `DerivedData/`, `.build/`, `*.xcuserstate`; `Pods/` by team choice |
| Flutter / Dart | `.dart_tool/`, `build/`, `.flutter-plugins-dependencies` |
| Ruby | `/.bundle/`, `/vendor/bundle`, `/log/*`, `/tmp/*` |
| PHP | `/vendor/` |
| .NET | `bin/`, `obj/`, `.vs/`, `*.user` |
| C / C++ | `build/`, `cmake-build-*/`, `*.o`, `*.a`, `*.so` |
| Terraform | `.terraform/`, `*.tfstate`, `*.tfstate.*`, `crash.log`, `*.tfvars` holding secrets (commit `*.tfvars.example`) |

## .editorconfig baseline

```ini
root = true

[*]
charset = utf-8
end_of_line = lf
insert_final_newline = true
trim_trailing_whitespace = true
indent_style = space
indent_size = 2

[*.{py,rs,java,kt,kts,swift,cs}]
indent_size = 4

[{Makefile,*.mk,go.mod,*.go}]
indent_style = tab

[*.md]
trim_trailing_whitespace = false
```

Match the indentation the code already uses: read a few files first.
