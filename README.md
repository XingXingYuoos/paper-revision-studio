# Paper Revision Studio (v2.0.2)

**Paper Revision Studio** 是一个面向学术论文精修的**三栏协同审阅与定稿工作台**（Three-Pane Precision Revision Studio）。它允许作者在同一个界面中**同时查看「① 原稿」|「② AI 拟改」|「③ 最终定稿」**，以零第三方依赖（Python 3.10+ 标准库 + 纯原生前端）在本地离线即开即用，并支持通过可选的 **Overleaf MCP** 接口一键校验锚点、强制留存历史快照、推送修改与触发云端编译。

A local, dependency-free workspace for comparing an original manuscript, a proposed revision, and a final draft side by side. It supports LaTeX import, local autosave, and optional Overleaf MCP integration. Python 3.10 or newer is required.

> 内置演示论文 *Drift-Aware Spectral Alignment for Cross-Site Urban Acoustic Monitoring* 为虚构示例。导入自己的论文后，请勿将稿件、审稿意见或访问凭据提交到公开仓库。


![三栏论文修订工作台，演示数据](docs/workspace.png)

*本截图使用随仓库提供的虚构演示论文。*

---

## 核心功能一览

本工具负责审阅和保存已有的修订内容，本身不会调用大模型或自动生成改稿；需要将拟改内容导入或填入稿件数据。

- **三栏同屏定稿（Three-Pane Studio）**：
  - **① 原稿（修改处标红）**：只读基准，逐词/逐字高亮即将被改动的原文片段。
  - **② AI 拟改（新改处加粗）**：只读拟改参考，高对比度加粗标出新增与改写内容。
  - **③ 最终定稿（实时自动保存）**：内置三种瞬时切换模式——`编辑`（直接润色、支持中文 IME 输入法防抖）、`比原稿`（实时核对个人定稿相对原稿的增删）、`比 AI`（实时核对个人微调相对 AI 提案的差异）。
- **无损层级 Diff 与逐段一键采用**：
  - 支持长章节分层对齐（段落 → 行 → 词/字无损对比），鼠标悬停任意段落时左右两栏联动高亮，点击 **`采用此段 →`** 即可将原稿或 AI 拟改的单个段落拼入最终定稿，且支持多步 **`撤销`**。
- **双语（中 / 英 LaTeX）对照与同步队列**：
  - 中文与英文 LaTeX 各自拥有独立三栏；提供 `净读 LaTeX` 开关（将 `\cite{}` / `\ref{}` 折叠为可读胶囊，不影响底层真实 LaTeX 源码）；直接改写中文定稿时自动标记「待译英文」，便于后续同步。
- **高效审阅交互**：
  - 支持 `三栏定稿` / `行内+定稿` / `上下三块` 三种布局、`同步滚动`、侧边目录一键折叠，以及快捷键（`[` 折叠目录、`↑`/`↓`/`j`/`k` 切换章节、`A` 确认修改、`N` 标为需再改并聚焦批注框）。
- **原子落盘、DNS 重绑定 / CSRF 防护与可选 Overleaf MCP 闭环**：
  - 全部修改以原子写入方式实时保存至 `data/state.json`（自动保留 `data/state.previous.json`），支持 Markdown 审定报告导出与 JSON 状态备份/恢复。
  - 服务端在**全部请求（GET / POST / OPTIONS）**入口执行严格 `Host` 白名单校验（默认仅放行本机回环 `127.0.0.1`、`localhost`、`[::1]`），降低本地服务遭遇 DNS 重绑定泄密或被跨站写入的风险；同时全部 `POST` 写接口强制要求 `Content-Type: application/json` 与同源头（`Origin` / `Sec-Fetch-Site` / `Referer`）一致。
  - 配置可选 `.overleaf.env` 后，推送前先校验 `main.tex` 唯一锚点，并**默认强制校验 `create_version` 返回明确的成功确认响应（空响应、无效结果、无法从协议确认成功或报错均默认中止云端写入）**，支持普通替换或 Track Changes 修订痕迹写入，并触发云端编译与站内 PDF 预览。

---

## 环境要求与依赖锁定

- **Python**：`>= 3.10`（**零第三方依赖**，仅使用 Python 标准库，详见 [`pyproject.toml`](./pyproject.toml) 与 [`requirements.txt`](./requirements.txt)）
- **浏览器**：任意现代桌面浏览器（Chrome / Edge / Firefox / Safari）

---

## 快速开始（1 分钟本地运行示例）

无需安装任何 pip / npm 包。克隆或下载仓库后，进入项目目录即可体验内置合成演示论文：

```bash
git clone https://github.com/XingXingYuoos/paper-revision-studio.git
cd paper-revision-studio
```

### Linux / macOS

```bash
./start.sh
# 或：python3 server.py --host 127.0.0.1 --port 18092
```

### Windows (PowerShell / CMD)

```bat
start.bat
:: 或：python server.py --host 127.0.0.1 --port 18092
```

启动后在浏览器访问：

```text
http://127.0.0.1:18092/
```

默认以**本地离线审阅模式**运行：你可以直接试玩三栏对比、悬停点击 `采用此段 →`、在右栏编辑定稿并切换 `比原稿` / `比 AI`、填写批注、点击 `确认修改`、重启服务验证持久化，以及导出 Markdown 审定报告或 JSON 备份。

---

## 导入你自己的 LaTeX 论文

内置零依赖导入脚本 `import_tex.py`，可将**单个**本地 `.tex` 文件（或已配置的 Overleaf 项目中的指定 `.tex` 文件）转换为 `data/manuscript.json`：

```bash
# 按章节 / 子节粒度导入（推荐，默认，适合三栏长文本审阅）
python3 import_tex.py path/to/your_main.tex   --brand "MyPaper"   --venue "NeurIPS 2026"   --granularity section   --out data/manuscript.json

# 如需按自然段逐段拆分：
python3 import_tex.py path/to/your_main.tex --granularity paragraph --out data/manuscript.json

# 或直接从已配置好的 Overleaf MCP 拉取指定 .tex 文件：
python3 import_tex.py --from-overleaf --tex-file main.tex --brand "MyPaper"
```

> **公开仓库提醒**：`data/manuscript.json` 包含在仓库中供演示使用。导入真实论文会覆盖此文件，请勿将修改后的真实论文提交或推送到公开仓库；`.gitignore` 不会自动保护已经被 Git 跟踪的文件。

> **多文件 LaTeX 说明**：`import_tex.py` 与 Overleaf 推送当前面向**单文件锚点**工作，**暂不递归展开** `\input{...}`、`\include{...}` 或 `\subfile{...}` 引用的子文件。若检测到上述指令，脚本会在终端给出明确警告；多文件项目可按需通过 `--tex-file sections/intro.tex` 分别针对单个子文件导入审阅。

如需重新生成内置演示数据并校验 `examples/demo_paper/main.tex` 的锚点唯一性：

```bash
python3 examples/demo_paper/build_demo_data.py
```

### `data/manuscript.json` 数据结构说明

每个待审条目位于 `items[]` 数组中，AI 改稿助手或外部脚本只需填充 `orig_zh`、`rev_zh`、`rev_en`、`hasProposal`、`changes` 与 `evidenceNote` 即可自动渲染红/粗差异：

```json
{
  "id": "intro-full",
  "section": "introduction",
  "code": "I. Intro",
  "title": "引言整节",
  "orig_zh": "中文原稿基准...",
  "rev_zh": "AI 拟改中文...",
  "orig_en": "Exact verbatim substring from main.tex (must occur once)...",
  "rev_en": "Proposed revised English LaTeX...",
  "hasProposal": true,
  "changes": [
    { "type": "replace", "text": "收紧首段动机论述" }
  ],
  "evidenceNote": "可选：对应实验/核验依据",
  "lineRange": "L20–L52"
}
```

---

## 可选：连接 Overleaf MCP（云端同步 / 推送 / 编译）

如果你使用支持 MCP Streamable HTTP 协议的 Overleaf 端点：

1. 复制配置模板并填入你自己的端点与令牌：
   ```bash
   cp .env.example .overleaf.env
   chmod 600 .overleaf.env
   ```
2. 编辑 `.overleaf.env`：
   ```ini
   OVERLEAF_MCP_URL=https://overleaf.example.com/project/<your_project_id>/mcp
   OVERLEAF_TOKEN=<your_overleaf_mcp_token>
   ```
3. 重启服务。凭据仅由 `server.py` / `overleaf_client.py` 在服务端读取，绝不暴露给浏览器前端。
4. 在工作台顶部点击 **「同步 Overleaf」** 校验 `main.tex` 锚点；定稿并勾选 **「确认修改」** 后，点击 **「推送至 Overleaf」**：
   - 系统默认**先创建 Overleaf 历史版本快照**，若快照创建失败会**立即中止云端写入**以防无法回滚；
   - 仅当目标为不支持版本标签的自建 Overleaf Community Edition 时，才可在推送弹窗中显式勾选「快照失败时仍允许继续写入」（默认关闭）。

---

## 部署与端口暴露安全说明

- **无内置登录认证**：本工作台面向单作者本机或受控内网使用，**不包含内置用户登录与权限认证机制**。直接启动（`server.py`、`start.sh`、`start.bat`、`deploy/paper-revision-studio.service`）默认仅监听回环地址 `127.0.0.1:18092`。
- **默认严格 `Host` 白名单（DNS 重绑定防护）**：所有 `GET`、`POST`、`OPTIONS` 请求均校验 `Host` 头；默认配置下仅放行本机回环主机（`127.0.0.1`、`localhost`、`[::1]`，含本机 SSH 隧道与 Docker 回环映射端口），拒绝未知外域 `Host`（返回 HTTP 403），防止 DNS 重绑定直接读取 `/api/bootstrap` 或绕过同源检查。
- **反向代理显式配置**：若通过 Nginx / Caddy 等鉴权反代域名访问，必须通过 `--allowed-hosts` 或环境变量 `ALLOWED_HOSTS` 显式列出反代主机（支持 `rev.example.com` 或精确端口 `rev.example.com:8443`，逗号分隔；通配符 `*` 会被自动忽略）：
  ```bash
  ALLOWED_HOSTS=rev.example.com python3 server.py --host 127.0.0.1 --port 18092
  ```
- **写接口 CSRF 防护**：全部 `POST /api/*` 接口均强制要求 `Content-Type: application/json`，并严格校验 `Origin`、`Sec-Fetch-Site` 与 `Referer` 同源一致性（基于已通过白名单校验的 `Host`，并忽略通配符 `CORS_ORIGIN=*`），阻止外部网页通过 `text/plain` 或表单简单 POST 篡改本地状态或误触发云端推送。
- **Docker 端口发布风险与安全用法（重要）**：
  - `deploy/Dockerfile` 在容器内部设置 `HOST=0.0.0.0` 仅是为了让 Docker 端口转发能连入容器命名空间，**切勿直接运行 `docker run -p 18092:18092`**——该参数会在宿主机所有网卡上暴露无认证端口，且在 Linux 上可能绕过 `ufw` 等宿主机防火墙规则！
  - 正确用法是始终将宿主机侧限定在回环地址（推荐使用已预配安全的 [`deploy/docker-compose.yml`](./deploy/docker-compose.yml)）：
    ```bash
    # 安全方式 1：使用内置 docker-compose.yml（仅发布 127.0.0.1:18092）
    docker compose -f deploy/docker-compose.yml up -d --build

    # 安全方式 2：显式指定宿主机回环映射
    docker build -f deploy/Dockerfile -t paper-revision-studio .
    docker run --rm -p 127.0.0.1:18092:18092 -v "$PWD/data:/app/data" paper-revision-studio
    ```
- **远程访问建议**：若部署在远程服务器上，优先使用 SSH 端口转发（`ssh -L 18092:127.0.0.1:18092 user@your-server`），或前置启用 HTTPS 与 Basic Auth / OAuth2 鉴权的反向代理（Nginx / Caddy）及私网 VPN（Tailscale / WireGuard）。
- **运行态文件隔离**：`data/state.json`、`data/state.previous.json`、`data/push_history.json`、`data/live_main.tex`、`data/latest_output.pdf` 及 `.overleaf.env` 均已列入 `.gitignore`。

---

## 目录结构

```text
paper-revision-studio/
├── server.py                     # 零依赖 HTTP 服务、CSRF 防护、原子持久化与 Overleaf MCP 代理
├── overleaf_client.py            # 纯标准库 Overleaf MCP JSON-RPC 客户端
├── import_tex.py                 # 单文件 LaTeX .tex 导入器（支持 section / paragraph 粒度）
├── start.sh / start.bat          # Linux/macOS 与 Windows 一键启动脚本（默认 127.0.0.1）
├── static/
│   ├── index.html                # 三栏审阅工作台页面结构
│   ├── style.css                 # 独立 --prs-* 浅色精密三栏样式表
│   └── app.js                    # 无损层级 Diff、同步滚动、逐段采用与状态管理控制器
├── fonts/                        # 5 个自托管 SIL OFL-1.1 开源字体子集 + OFL-1.1.txt
├── data/
│   └── manuscript.json           # 预生成的合成演示论文数据
├── examples/demo_paper/
│   ├── main.tex                  # 100% 虚构合成演示 LaTeX 论文
│   └── build_demo_data.py        # 演示数据生成与锚点唯一性校验脚本
├── deploy/
│   ├── Dockerfile                # 容器构建文件（需配合 -p 127.0.0.1:18092:18092 使用）
│   ├── docker-compose.yml        # 默认仅映射宿主机 127.0.0.1 的 Compose 模板
│   └── paper-revision-studio.service
├── pyproject.toml / requirements.txt
├── .env.example / .gitignore
├── LICENSE                       # MIT 许可证
└── THIRD_PARTY_NOTICES.md        # 第三方字体许可与归属
```

---

## 已知限制

1. **多文件 LaTeX 暂不递归导入**：`import_tex.py` 仅解析单个 `.tex` 文件，不递归展开 `\input{}`、`\include{}` 或 `\subfile{}`；多文件项目需按子文件单独导入（`--tex-file`）。
2. **单写者本地状态**：使用本地 `data/state.json` + 线程锁存储，未实现多人同时编辑同一章节的实时冲突合并（CRDT/OT）。
3. **无内置鉴权**：默认绑定 `127.0.0.1`；远程多端访问须配合 SSH 隧道或带鉴权的反向代理，Docker 部署须使用 `-p 127.0.0.1:18092:18092`。
4. **中文字体为常用字子集**：`fonts/noto-sans-sc-var.woff2` 与 `fonts/noto-serif-sc-var.woff2` 覆盖约 2,380–2,475 个常用中文及标点字形，生僻字自动回退至操作系统字体（详见 `THIRD_PARTY_NOTICES.md`）。
5. **中文改稿不会自动机翻英文**：修改中文定稿栏会自动标出「待译英文」并生成提示口令，不会在未配置 LLM 的前提下静默改写英文 LaTeX 源码。
6. **纯本地离线模式下无法云端编译 PDF**：离线模式完整支持审阅、三栏定稿、持久化与导出，云端推送和 PDF 编译需配置有效的 Overleaf MCP 端点。

---

## 许可证与第三方归属

- **项目源代码**：[`LICENSE`](./LICENSE)（MIT License）。
- **随附字体文件**：`fonts/*.woff2` 全部遵循 **SIL Open Font License 1.1**，完整归属和版权声明见 [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md) 与 [`fonts/OFL-1.1.txt`](./fonts/OFL-1.1.txt)。
