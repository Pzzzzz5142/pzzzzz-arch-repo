# pzzzzz-arch-repo

个人自建的 Arch Linux 二进制软件包仓库（pacman 源名 `[pzzzzz]`），由 GitHub Actions 自动跟踪上游版本、校验完整性、在官方 Arch 容器中构建并验证，再发布到 GitHub Releases。

这样本机可以直接用 `pacman` / `yay` 安装和升级，无需依赖第三方社区 AUR 维护者。

## 已收录软件包

| 包名 | 命令 / 提供 | 说明 | 上游来源 | 自动更新 |
| :--- | :--- | :--- | :--- | :--- |
| `herdr` | `herdr`（`provides: herdr-bin`） | 面向 AI 编程 Agent 的终端复用器 | [herdrdev/herdr](https://github.com/herdrdev/herdr) + [herdr.dev/latest.json](https://herdr.dev/latest.json) 交叉校验（SHA-256） | 每 2 小时 |
| `antigravity-cli` | `agy`（`provides: agy, antigravity-cli-bin`） | Google Antigravity CLI | Google 官方 `linux_amd64.json` 清单 + GCS 发布包（SHA-512） | 每 2 小时 |

## 在 Arch Linux 上接入并使用

在 `/etc/pacman.conf` 末尾添加（或直接 `Include` 本仓库的 `pzzzzz.conf`）：

```ini
[pzzzzz]
SigLevel = Optional
Server = https://github.com/Pzzzzz5142/pzzzzz-arch-repo/releases/download/arch-repo
```

之后直接用 `pacman` 或 `yay` 安装和更新：

```bash
sudo pacman -Syu herdr antigravity-cli
# 或
yay -Syu herdr agy
```

> 说明：
> - 当前输出的 Arch 包和仓库数据库未签名，`SigLevel = Optional` 仅作用于 `[pzzzzz]` 源，不要修改全局 `SigLevel`。
> - 如果此前用官方脚本把 `agy` 装在了 `~/.local/bin/agy`，安装本源的 `antigravity-cli`（`/usr/bin/agy`）后可删掉 `~/.local/bin/agy`，避免 PATH 优先级遮挡。

## 如何新增一个软件包

在 `packages/<包名>/` 下新建目录，放入 2~3 个文件并推送到 `main` 即可自动构建发布：

1. **`packages/<包名>/package.json`**（声明上游跟踪规则）：
   - **GitHub Releases 模式**（`"source_type": "github_release"`）：
     ```json
     {
       "pkgname": "example",
       "source_type": "github_release",
       "github_repo": "owner/repo",
       "asset_name": "example-linux-x86_64.tar.gz",
       "source_filename": "example-{version}-x86_64.tar.gz",
       "version_prefix": "v"
     }
     ```
     可选字段：`"checksum_asset": "SHA256SUMS"` 或 `"manifest": { ... }` 交叉校验。
   - **JSON 清单模式**（`"source_type": "json_manifest"`）：参考 `packages/antigravity-cli/package.json`，支持 `sha256` / `sha512` 与 `allowed_url_prefix` 校验。
   - **手动维护模式**（`"source_type": "manual"`）：CI 跳过自动版本检测，仅按你提交的 `PKGBUILD` 构建。
2. **`packages/<包名>/PKGBUILD`**：标准 Arch `PKGBUILD`（单行 `pkgver=`、`pkgrel=`、`source=()`、`sha256sums=()` 或 `sha512sums=()`）。
3. **`packages/<包名>/verify.sh`**（可选）：在干净 Arch 容器装完包后执行的冒烟测试脚本（例如检查 `--version` 和 `ldd`）。

## CI 流水线机制

- **定时跟踪（每 2 小时）**：调用 `scripts/update.py` 检查上游版本，拒绝版本回退和同版本替换产物；若所有包均已是最新且已发布，则直接跳过 Docker 构建。
- **静态检查与单测**：`actionlint`、`shellcheck`、`bash -n` 与 `unittest`。
- **容器构建与验证**：在 `archlinux:base-devel` 容器内以非 root 用户运行 `makepkg`，再在第二个干净 Arch 容器里通过 `[pzzzzz]` 本地源执行 `pacman -Syu`、文件完整性检查（`pacman -Qkk`）及各包自定义 `verify.sh`。
- **安全发布**：先上传 `.pkg.tar.zst`（保留已有旧版本包，不覆盖同版本文件），基于 `packages/*` 全部活跃包重建 `pzzzzz.db*` / `pzzzzz.files*`，最后上传数据库与 `.ready` 完成标记，并把更新后的 `PKGBUILD` / `.SRCINFO` / `upstream.json` 写回 `main`。

## 本地复现 CI

```bash
python scripts/update.py
python -m unittest discover -s tests -v
docker run --rm -v "$PWD:/repo:ro" -w /repo rhysd/actionlint:latest -color
docker run --rm --entrypoint shellcheck -v "$PWD:/repo:ro" -w /repo rhysd/actionlint:latest scripts/*.sh packages/*/verify.sh
docker run --rm -v "$PWD:/work" -w /work archlinux:base-devel bash scripts/build.sh
docker run --rm -v "$PWD:/work:ro" -w /work archlinux:base-devel bash scripts/verify.sh
```
