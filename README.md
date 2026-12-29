# 自动填报平台 · Auto Reporting Platform

> 面向项目经营与管理会计报告的轻量、本地、可追溯报表生产线。
> Python 3.12 · FastAPI · Vue 3 · Element Plus · SQL Server Express

[![Public demo data](https://img.shields.io/badge/demo_data-100%25_synthetic-0f766e)](#数据与隐私声明)
[![No license](https://img.shields.io/badge/license-not_specified-64748b)](#许可与使用边界)

本项目把“取数—口径—计算—发布—留痕—导出”做成普通财务和业务同事可以使用的浏览器工作台。它不是一个面向公网的大型 SaaS，而是一个从项目一线管理会计场景沉淀出来的**本地受控原型**：在一台普通 Windows 电脑上，用浏览器完成固定 Excel 表样、动态明细表、版本化数据集、手工填报、受控公式和快照导出。

> **公开仓库声明｜全合成演示数据**
> 本仓库为公开发布版。所有演示公司、项目、人员、合同、发票、日期、金额和比率均为程序生成的虚构数据；不再包含任何真实财务数据、原始账簿、客户资料、账号密码清单、内部截图或历史交付物。
> 外部真实数据从未随本仓库发布。代码中保留了业务领域模型与少量内部协议字段名（如内置示例账套代码 `M`、年度表命名规则），但不对应任何可用的真实数据源。

## 目录

- [能做什么](#能做什么)
- [界面预览](#界面预览)
- [从 clone 到启动](#从-clone-到启动)
- [数据库连接怎么处理](#数据库连接怎么处理)
- [合成演示数据包含什么](#合成演示数据包含什么)
- [项目结构](#项目结构)
- [验证与测试](#验证与测试)
- [数据与隐私声明](#数据与隐私声明)
- [许可与使用边界](#许可与使用边界)

## 能做什么

- **固定网格表样**：类电子表格的公式、动态文字、手填期间值与报告模板。草稿可反复修改并现场预览，发布产生版本，正式运行产生不可回改的快照，并可导出带格式的 Excel。
- **版本化数据集**：把项目、发票等业务事实整理成带字段类型的表；每次导入、修订、作废都会产生新版本，旧版本仍可回看。
- **上下文表样**：对会“长行”的明细自动按报告期间过滤、逐行计算、按月分组和有序累计。公开演示使用 110 条**虚构发票**展示行级计算。
- **手工录入与项目输入**：全局手工表（如月度目标）和项目专属指标按期间保存，支持沿用上期、修改留痕与未保存离开提醒。
- **受控计算与语义模型**：公式由服务端白名单解析，不使用任意代码执行；金额用十进制数计算，缺失值不冒充 0。代码保留了余额/损益、资金、收业主款等语义模型，供连接自己的数据源后配置。
- **权限与治理**：`admin` / `editor` / `viewer` 平台角色叠加工作区成员关系；会话版本、受控导出、MCP 令牌与提案审批、审计记录等机制均在代码中。
- **本地部署、低成本**：复用现有 Windows 办公电脑与 SQL Server Express；直接采购成本为 0 元，不需要外部云服务。

> 说明：公开仓库的主线演示聚焦**合成项目月报 + 合成发票数据集**。真实账簿接入属于部署方的数据配置，仓库不附带 Entries 账簿、真实资金台账或历史 M 报表明细。

## 界面预览

以下截图均由本仓库的**全合成演示库**启动后实际截取，不含真实数据。

### 登录页

![登录页](docs/assets/login.png)

### 项目工作区

![项目工作区](docs/assets/workspaces.png)

### 固定表样预览（合成数据）

![固定表样预览](docs/assets/template-preview.png)

## 从 clone 到启动

### 前置条件（完整应用）

| 组件 | 要求 |
|---|---|
| 操作系统 | Windows 10/11（完整应用当前以 Windows 集成认证为默认路径） |
| Python | 3.12 |
| Node.js | 24+（前端纯逻辑测试直接运行 TypeScript，使用 Node 原生类型剥离；构建也可用 20+） |
| 数据库 | SQL Server 2022 Express（默认实例 ` .\SQLEXPRESS `） |
| ODBC | ODBC Driver 17 for SQL Server |
| 浏览器 | Chrome / Edge 等现代浏览器 |

> 只想查看代码或运行前端？安装 Node 24+ 后执行 `npm ci --prefix web`、`npm run build --prefix web` 即可。后端纯逻辑测试不需要 SQL Server，见[验证与测试](#验证与测试)。

### PowerShell 快速开始

```powershell
git clone https://github.com/alittleeraser/auto-reporting-platform.git
cd auto-reporting-platform
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1
```

`setup.ps1` 会：

1. 如果不存在 `.env`，自动从 `.env.example` 复制一份（`.env` 已被忽略，不进入 Git）。
2. 按锁定版本安装 Python 与前端依赖，并执行前端生产构建。
3. 用当前 Windows 账号在本地 SQL Server 中创建两个**独立的演示库**（默认 `ReportPlatformSample` 与 `ReportPlatformSampleSource`），执行数据库迁移并写入**全合成**演示数据。

看到 `准备完成` 后，保持终端开启，浏览器访问 **http://127.0.0.1:8000**；接口文档在 `/docs`。

**仅用于本地演示的虚构账号**：

| 账号 | 口令 | 角色 | 用途 |
|---|---|---|---|
| `admin` | `Demo@2026` | 平台管理员 | 完整演示/管理 |
| `editor02` | `Demo@2026` | 业务编辑 | 所属工作区可写 |
| `viewer` | `Demo@2026` | 查看用户 | 只读 |

> 这是演示库的固定虚构口令，**不是任何真实账号密码**。公网或多人共享环境不要启用演示模式，也不要复用这些口令。

### 重置或重新生成演示数据

先停止应用，再执行：

```powershell
$env:RPT_DEMO_MODE = "true"
python -m app.seed --reset
Remove-Item Env:RPT_DEMO_MODE
```

`--reset` 只删除并重建 `.env` 中配置的 `RPT_META_DB` 和 `RPT_DEMO_DB` 两个库，**不会**动其他数据库。请先确认这两个库名不是生产库。合成发票 JSON 可单独由 `python scripts/generate_synthetic_invoice_seed.py` 复现。

### 非演示的空库启动（自建真实数据）

```powershell
# 先编辑 .env：RPT_DEMO_MODE=false，并设置自己的库名
$env:RPT_BOOTSTRAP_ADMIN_PASSWORD = "至少12位的强随机口令"
python -m app.seed
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

非演示模式只创建管理员，不写固定演示账号，不写任何合成业务数据。之后在界面里创建自己的工作区、数据源、数据集和表样。

## 数据库连接怎么处理

### 1. 仓库不放数据库、备份或凭据

- 不上传 `.bak`、`.sqlite`、本地 `data/`、`backups/`、日志或 `.env`。
- SQL Server 连接信息只放本机 `.env`（已忽略）或系统环境变量；仓库只提供 **`.env.example` 占位模板**。
- 默认走 Windows 集成认证（`Trusted_Connection=yes`），不需要在源码中写数据库账号、密码或服务器密码。运行应用的 Windows 账号必须能访问 SQL Server 并被授予对应权限。
- 生产环境请使用独立的低权限数据库账号，配置 `RPT_SECRET_KEY`（至少 32 位）、`RPT_COOKIE_SECURE=true`、HTTPS 与可信证书，并关闭 `TrustServerCertificate`。源码/文档中不会出现真实密钥。

### 2. clone 后通过环境变量连接自己的 SQL Server

复制 `.env.example` 为 `.env`，按本机修改：

| 变量 | 说明 | 演示默认值 |
|---|---|---|
| `RPT_SQL_SERVER` | SQL Server 实例名/地址 | `.\SQLEXPRESS` |
| `RPT_SQL_DRIVER` | ODBC 驱动名 | `ODBC Driver 17 for SQL Server` |
| `RPT_META_DB` | 元数据库（用户、工作区、表样、快照等） | `ReportPlatformSample` |
| `RPT_DEMO_DB` | 合成演示业务库（仅示例项目主数据） | `ReportPlatformSampleSource` |
| `RPT_DATA_DIR` | 上传、日志、密钥等本机数据目录 | 根目录 `data/`（被忽略） |
| `RPT_COOKIE_SECURE` | 生产 HTTPS 时设 `true` | `false` |
| `RPT_SECRET_KEY` | 会话签名密钥；留空会生成本机文件 | 空 |

> **为什么演示库名不再是 `ReportPlatform`？** 为了防止 clone 的演示脚本碰到你本机原有的同名内部库，公开版将默认示例库命名为 `ReportPlatformSample` / `ReportPlatformSampleSource`。如已有自己的库，请改名后再运行 `setup.ps1`。
>
> 当前核心连接路径使用 Windows 集成认证；如需 SQL 登录或跨平台容器化，可扩展 `app/db.py` 的连接配置（界面里登记的外部数据源已支持加密保存账号/密码）。不要把密码写进 URL、源码或提交历史。

### 3. 换成自己的业务数据

- 应用启动后，由管理员在“数据源/工作区/数据集/变量/表样”等页面配置**你自己的只读来源**。
- 真实账簿、年度分表、资金台账和发票底表不属于本公开仓库；需要由有权限的实施者按实际数据库登记并做最小权限授权。
- 本地 `data/` 中生成的账簿快照等运行缓存不会提交；如为真实数据，分享日志或排障输出前请先脱敏。

## 合成演示数据包含什么

`setup.ps1` 的演示数据来自仓库内源码，全部可用固定随机种子复现：

- **虚构公司/项目**：12 个项目、4 个业务板块及虚构负责人，见 `app/demo_data.py`。
- **月度实际与目标**：2026-10、2026-11 两个期间的虚构目标、实际、修订批次与示例 Excel（`app/demo_data.py` 生成）。
- **预算级示例**：项目月度产值数据集、表样与两个公共变量。
- **虚构发票**：110 张 `DEMO-INV-0001`–`DEMO-INV-0110`，日期 2021-10 至 2026-11，金额/税率/留存/预付款比例均由固定种子生成；由 `scripts/generate_synthetic_invoice_seed.py` 重建。
- **账号**：只有本地演示三账号（bcrypt 哈希入库）；真实账号数据从未进入仓库。

不包含：真实凭证分录、M 账簿快照、真实资金表、真实业主发票、公司文件、员工通讯录、交付报告、账号清单、历史导入的原始 Excel、旧代码或临时文件。

## 项目结构

```text
app/
  main.py / api.py / config.py / db.py / security.py
  migrations.py / migrate.py / sql/                 版本化数据库迁移
  demo_data.py / seed.py / demo_assets/            全合成公开演示数据与初始化
  invoice_context_templates.py                     数据集/上下文表样种子
  engine/                                          数据集算子与流水线
  services/                                        受控公式、上下文引擎、数据集、权限、MCP 等
web/
  src/                                              Vue 3 + Element Plus 前端
  tests/unit-editor-logic.mjs                       纯逻辑单元测试（10 项）
  package.json / package-lock.json
tests/                                              公共纯逻辑 pytest（无 SQL Server 依赖）
scripts/
  setup.ps1 / start.ps1 / verify.ps1                安装、启动、质量门禁
  generate_synthetic_invoice_seed.py               合成发票数据生成器
docs/                                               数据库与数据边界说明
.github/workflows/ci.yml                            公开 CI（前端 + 后端纯逻辑）
```

## 验证与测试

本地（不需要 SQL Server 的快速门禁）：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

等价命令：

```powershell
python -m compileall -q app
python -m pytest -q tests
npm --prefix web run test:unit
npm --prefix web run typecheck
npm --prefix web run build
```

公开仓库包含 **15 个后端纯逻辑测试**与 **10 个前端纯逻辑测试**，并有 GitHub Actions 自动执行。完整 SQL Server 集成测试、8 套 Playwright 浏览器验收以及依赖真实数据集值的测试仅用于内部受控环境，不随公开仓库发布。

需要验证本机数据库安装时，可先 `setup.ps1`，启动后手动检查登录、项目工作区、月度表样预览与发票数据集页面。数据库连通与种子初始化失败时，脚本会给出明确退避提示，不会把错误吞掉。

## 数据与隐私声明

这是一份**全合成演示数据的公开清理版**：

- 未提交真实财务数据、真实客户/员工个人信息、连接凭据、访问令牌、密码哈希或审计日志。
- 未提交内部来源文件：真实账簿快照、真实资金表、真实收业主款工作簿、历史导入文件、旧报告、内部截图、账号 Excel 与个人交付物。
- `.env`、`data/`、`backups/`、`demo_files/`、临时目录、构建产物和本地交付包已在 `.gitignore` 排除。
- 代码中的业务术语与表样/公式示例用于展示能力；`M` 是内置示例账套代码，不代表任何真实项目数据。
- 如果你 fork 后要接入真实数据，请遵守你所在单位的保密、网络安全与个人信息保护制度，不要把真实数据库、截图或导出文件提交到公开仓库。

更详细的数据库与脱敏说明见 [docs/database-and-data.md](docs/database-and-data.md)。

## 许可与使用边界

- 本公开仓库**尚未添加开源许可证**；未经权利人明确授权，不自动授予复制、修改、分发或商用的许可。
- 这是本地受控原型，不是面向公网的生产 SaaS。公开部署前仍需补齐账号生命周期、MFA/SSO、共享限流、高可用、监控告警、备份演练和正式的最小权限方案。
- 如发现仓库中误含敏感信息，请通过仓库的 Security Advisory 私下联系维护者，不要在公开 Issue 中粘贴敏感内容。

---

**技术栈**：Python · FastAPI · pyodbc · SQL Server Express · Vue 3 · Vite · Element Plus · Pydantic
