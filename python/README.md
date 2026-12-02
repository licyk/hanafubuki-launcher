# hanafubuki

[Hanafubuki](https://github.com/licyk/Hanafubuki-dev) 桌面版 / 便携版的下载与管理 CLI 工具。
**仅使用 Python 标准库**，无需安装任何第三方依赖。

## 功能

- **下载** Hanafubuki 的安装包 (NSIS / MSI / DMG / AppImage / deb / rpm) 或便携版 (Launcher)
- **指定下载位置**、版本、平台、架构、制品类型，全部有合理默认值
- **断点续传**：连接中断后从 `.part` 文件继续，Ctrl+C 不丢失进度
- **解压安装**：便携版自动解压并定位可执行文件；安装包可静默或交互安装
- **查询**：版本列表、平台/架构/制品类型矩阵、当前平台最新版详情，支持 JSON 输出
- **数据源切换**：ModelScope (默认) / Hugging Face / 自动回退，支持 `ms` / `hf` 别名
- **代理**：自动检测系统代理 (Windows 注册表 / Linux gsettings & kioslaverc / macOS scutil) 并测试连通性，也可手动指定或禁用
- 彩色输出、对齐表格、单行刷新进度条，全部由标准库实现

## 安装

要求 Python ≥ 3.10。

```bash
pip install .
# 或以可编辑模式安装便于开发
pip install -e .
```

也可以不安装直接运行：

```bash
python -m hanafubuki --help
```

## 快速开始

```bash
# 下载当前平台推荐的安装包 (Windows: NSIS, macOS: DMG, Linux: AppImage), 最新版
hanafubuki download

# 下载便携版 (Launcher) 并解压
hanafubuki download --variant portable --extract

# 指定版本、制品类型与保存目录
hanafubuki download --version 0.4.20 --kind msi --dest D:\Apps\Hanafubuki

# 为其他平台下载
hanafubuki download --platform linux --arch aarch64 --dest ./out

# 使用 Hugging Face 数据源
hanafubuki --source huggingface download

# 网络不通时指定代理 / 禁用代理
hanafubuki --proxy http://127.0.0.1:7890 list
hanafubuki --no-proxy list

# 下载后静默安装到指定目录
hanafubuki download --install --install-dir "D:\Apps\Hanafubuki" -y
```

默认保存位置：`~/Downloads/Hanafubuki` (安装包) 或 `~/Downloads/Hanafubuki-Portable` (便携版)。

## 查询

```bash
hanafubuki list                     # 最新版的全部制品 (默认折叠, --all 展开全部版本)
hanafubuki list --platform windows --kind nsis --all
hanafubuki versions                 # 只列版本号
hanafubuki versions --variant portable          # 便携版的全部版本 (独立版本线, 如 0.1.28)
hanafubuki list --variant portable --all        # 便携版全部版本的全部目标
hanafubuki list --variant portable --platform linux
hanafubuki platforms                # 平台 / 架构 / 制品类型矩阵, 以及便携版可用目标
hanafubuki info                     # 当前平台最新版安装包与便携版详情
hanafubuki info --platform macos --arch aarch64

# 机器可读输出
hanafubuki --json list --platform windows
hanafubuki --json info
```

## 命令行参考

### 全局选项

| 选项 | 说明 |
| --- | --- |
| `--source NAME` | 数据源：`auto` (**默认**，ModelScope 优先，失败回退 HF) / `modelscope` / `huggingface`；别名 `ms` / `hf` |
| `--timeout SEC` | HTTP 请求超时秒数 (默认 30) |
| `--no-color` | 禁用彩色输出 (设置 `NO_COLOR` 环境变量等效) |
| `--json` | 以 JSON 输出 (适用于查询类命令) |
| `--debug` | 出错时显示堆栈 |
| `--proxy auto\|URL` | 代理：`auto` (**默认**，检测系统代理并测试连通性) 或代理地址，如 `http://127.0.0.1:7890`、`socks5://127.0.0.1:1080` |
| `--no-proxy` | 禁用代理直连，显式忽略系统与环境中的代理设置 (与 `--proxy` 互斥) |
| `--version` | 显示工具版本 |

### 数据源

| 取值 | 行为 |
| --- | --- |
| *(不传)* / `auto` | **ModelScope 优先，失败时自动回退到 Hugging Face** (默认，容错) |
| `modelscope` / `ms` | 只使用 ModelScope，不回退 |
| `huggingface` / `hf` | 只使用 Hugging Face，不回退 |

默认开启容错：ModelScope 不可用 (网络不通、返回错误或清单校验失败) 时会自动切换到 Hugging Face，
并在最终失败时列出每个源的失败原因。显式指定单一数据源时不回退，行为可预测。

### 代理

| 模式 | 行为 |
| --- | --- |
| `--proxy auto` (默认) | 读取系统代理设置 → TCP 连通性测试 → 通过则使用，否则直连并提示 |
| `--proxy URL` | 严格使用指定代理；即使连通性测试失败也会应用 (并在 `NET` 行给出警告)，请求失败时退出码 3 |
| `--no-proxy` | 直连；同时清除进程内的 `HTTP_PROXY` / `HTTPS_PROXY` 并设置 `NO_PROXY=*` |

系统代理检测来源：Windows 注册表 `Internet Settings` (支持 `http=` / `socks=` / 裸 `ip:port`)，
Linux GNOME `gsettings` → KDE `kioslaverc`，macOS `scutil --proxy`。
运行时会打印一行 `NET ...` 说明实际生效的代理 (`--json` 模式下静默)。

> 禁用代理时使用显式的 `ProxyHandler({})`，而不是只删除环境变量 ——
> 因为 urllib 在 Windows 上还会回退读取注册表中的系统代理。

### `download`

| 选项 | 说明 |
| --- | --- |
| `--variant TYPE` | **版本类型**：`installer` (安装包, **默认**) / `portable` (便携版) |
| `--version X.Y.Z` | 版本号，默认最新版。安装包与便携版均可指定历史版本 |
| `--platform OS` | `windows` / `macos` / `linux`，默认当前平台 (别名: `win`, `mac`) |
| `--arch ARCH` | `x86_64` / `aarch64`，默认当前架构 (别名: `amd64`, `arm64`) |
| `--kind KIND` | 制品类型，默认平台推荐：Windows `nsis`, macOS `dmg`, Linux `appimage` (别名: `exe`, `zip`, `app`) |
| `--dest DIR` | 下载目录 |
| `--overwrite` | 已存在同名文件时重新下载 (默认复用) |
| `--no-progress` | 不显示进度条 (非 TTY 下自动关闭) |
| `--extract` | (便携版) 下载后解压 |
| `--extract-dir DIR` | (便携版) 解压目录，默认 `<dest>/<文件名去扩展名>` |
| `--install` | (安装包) 下载后运行安装程序 |
| `--install-dir DIR` | (安装包) 安装目录 (NSIS `/D=`, MSI `INSTALLDIR=`) |
| `--interactive` | (安装包) 显示安装向导，默认静默 |
| `--no-wait` | (安装包) 启动安装程序后不等待 |
| `-y, --yes` | 跳过安装前确认 |

### `list` / `info`

接受与 `download` 相同的 `--platform` / `--arch` / `--kind` / `--version` 过滤参数。
`list` 另有 `--all` 展开全部版本。

### 退出码

| 退出码 | 含义 |
| --- | --- |
| 0 | 成功 |
| 1 | 下载或安装失败 |
| 2 | 参数错误 |
| 3 | 数据源不可用，或请求的版本/制品不存在 |
| 130 | 用户中断 (Ctrl+C) |

## 数据源

与 Hanafubuki 官方站点 (`site/src/lib/download.ts`) 完全一致，两个镜像按优先级自动回退：

| 数据源 | 安装包目录 | 安装包最新版 | 便携版目录 | 便携版最新版 |
| --- | --- | --- | --- | --- |
| ModelScope | `…/resolve/master/hanafubuki/versions.json` | `…/hanafubuki/latest.json` | `…/hanafubuki-launcher/versions.json` | `…/hanafubuki-launcher/latest.json` |
| Hugging Face | `…/resolve/main/hanafubuki/versions.json` | `…/hanafubuki/latest.json` | `…/hanafubuki-launcher/versions.json` | `…/hanafubuki-launcher/latest.json` |

清单格式会按官方规则严格校验：固定顶层键、产品标识 `org.licyk.hanafubuki`、稳定版语义化版本、
版本降序且不重复、制品必须命中官方目标矩阵且文件名符合命名规则、URL 必须为 https 且包含文件名。

> 安装包 (Hanafubuki 桌面版) 与便携版 (Hanafubuki Launcher) 是两个独立版本线，
> 各自有自己的版本号 (例如 `0.4.25` 与 `0.1.28`)。
> 便携版目录的格式与安装包不同：每个版本是一份 `latest.json` 格式的条目 (`platforms.{os}.{arch}`)，
> 没有 `size` 字段。
>
> 注意：便携版 Launcher **启动时会自动更新到最新版**，所以下载旧版本没有实际意义，
> `--version` 对便携版更多是查询/留档用途。各版本文件名相同也不构成问题。

## 项目结构

```
hanafubuki/
├── __main__.py          # python -m 入口
├── core/                # 领域模型、常量、平台检测 (无 IO)
│   ├── models.py        #   Artifact / ReleaseCatalog / LauncherManifest, 版本比较, 命名规则
│   └── platform.py      #   主机平台检测, 默认制品类型推荐
├── network/             # 系统代理检测与应用 (移植 sd-webui-all-in-one proxy.py)
│   └── proxy.py         #   Windows/Linux/macOS 代理读取, TCP 连通性测试, ProxySettings
├── sources/             # 数据源定义、HTTP、清单解析与制品选择
│   ├── definitions.py   #   ModelScope / Hugging Face 源, 默认值与别名
│   ├── http.py          #   urllib + 超时 + 指数退避重试, 进程级 opener (含代理配置)
│   ├── catalog.py       #   versions.json 校验
│   ├── latest.py        #   latest.json / launcher latest.json 校验
│   ├── resolver.py      #   按优先级遍历数据源, 选择制品
│   └── exceptions.py
├── downloader/          # 文件下载 (Range 续传, 进度条, 校验)
├── installer/           # 便携版解压 (zip/tar.gz) 与安装包执行
├── utils/               # ANSI 彩色、格式化、表格、进度条、终端交互
└── cli/                 # argparse 命令行 (注册方式参考 sd-webui-all-in-one)
    ├── __init__.py      #   根解析器与 main()
    ├── argparse_helpers.py
    ├── helpers.py       #   参数类型与共享输出
    ├── download.py      #   register_download
    └── query.py         #   register_query: list / versions / platforms / info
```

分层约束：`cli` → `downloader` / `installer` → `sources` → `network` / `core`；`utils` 被各层使用。
模块间一律使用绝对路径导入 (`from hanafubuki.xxx import …`)。

## 开发

用 [uv](https://docs.astral.sh/uv/) 安装检查工具 (pytest / ruff / ty，声明在 `[dependency-groups] dev`)：

```bash
uv sync

# 运行测试 (不触网; fixtures 为真实清单快照)
uv run pytest

# 代码检查
uv run ruff check && uv run ruff format --check
uv run ty check
```

三个工具的检查范围都配置在 `pyproject.toml` 里 (`testpaths` / `tool.ty.src` / 项目根)，所以命令不需要带路径；
在 `python/` 目录下运行即可。

仓库的 CI 工作流 (`.github/workflows/python.yml`) 在 `python/` 下的文件变动时运行以上三项检查，
用 `uv run --directory python …` 从仓库根目录调用。

### 发布到 PyPI

版本号在 `hanafubuki/version.py`。推送到 `main` 且该文件有改动时, `.github/workflows/pypi-release.yml`
先运行以上三项检查, 再用 `build` 构建 sdist / wheel、`twine check` 校验并上传到 PyPI
(包名 `hanafubuki`, 凭据为仓库 secret `TWINE_PASSWORD`)。PyPI 已存在的版本会被 `--skip-existing` 跳过。

## 许可证

GPL-3.0
