# 数据库、配置与公开数据边界

## 1. Clone 后连接数据库

本项目是本地优先应用。默认只需要一台装有下列组件的 Windows 电脑：

- SQL Server 2022 Express，实例默认 `.\SQLEXPRESS`
- ODBC Driver 17 for SQL Server
- Python 3.12 与 Node.js 20+（构建前端时）

`scripts/setup.ps1` 会在项目根目录创建 `.env`（若不存在），随后：

1. 用 Python 的 `pyodbc` 以 **Windows 集成认证** 连接 SQL Server。
2. 在本地实例中创建两个示例库：`RPT_META_DB`（默认 `ReportPlatformSample`）与 `RPT_DEMO_DB`（默认 `ReportPlatformSampleSource`）。
3. 执行幂等基线 SQL 与带校验和的数据库迁移。
4. 写入全合成演示数据。

### .env 变量

详见仓库根目录的 [.env.example](../.env.example)。关键点：

- **不要把 `.env`、SQL 密码、密钥或数据库备份提交到 Git。**
- `.env` 优先级低于已存在的进程环境变量；生产环境推荐由系统环境或安全密钥服务注入。
- 演示默认库名与内部历史库名不同，避免误删已有库。运行 `python -m app.seed --reset` 前务必确认 `.env` 里的库名是演示专用库。
- 当前 `app/db.py` 的默认核心连接走 Windows 集成认证；外部业务数据源（界面登记）可保存账号密码并加密存储。需要 SQL 用户名密码登录或 Linux 容器时，请扩展 `app/db.py` 的默认连接配置并做安全测试。
- 非演示环境必须设置至少 12 位的 `RPT_BOOTSTRAP_ADMIN_PASSWORD`；生产还应设置 `RPT_SECRET_KEY`（至少 32 位）、`RPT_COOKIE_SECURE=true`、HTTPS，并给 SQL Server 使用最小权限专用账号。

## 2. 数据从哪来

| 数据 | 来源 | 是否进入 Git |
|---|---|---|
| 应用源代码、迁移 SQL、前端构建配置 | 原创工程代码 | 是 |
| 演示项目、月度目标/实际、发票 JSON | `app/demo_data.py` 或 `scripts/generate_synthetic_invoice_seed.py` 确定性生成 | 是（全合成） |
| 运行时数据库 `.mdf/.ldf`、上传文件、运行日志、密钥 | 首次初始化/使用时在本机生成 | 否（`.gitignore`） |
| 真实账簿、Entries、内部合同/资金/发票、报告与账号清单 | 不随公开仓库分发 | **否** |

## 3. 公开版采用的脱敏方案

采用 **全量合成演示数据（方案 A）**：

- 不复用真实业务的发票号、客户、合同、日期或金额；`DEMO-INV-0001` 等 110 条发票全部由固定随机种子产生，见生成器源码。
- 不使用真实会计凭证分录、账簿快照或资金台账作为种子。
- 不使用从真实数据导出的统计基线、回归期望值或内部截图。
- 仅保留实现能力所需的通用结构、公式语义、字段名和虚构业务场景。
- 公开前对源码、种子、测试做关键词与数值扫描，确保原先真实派生样例（真实账簿快照/资金 xlsx/收业主款 xlsx/内部报告等）没有进入提交。

## 4. 如何确认仓库仍是合成数据

```powershell
python scripts/generate_synthetic_invoice_seed.py  # 重新生成，不应改变语义
python -m pytest -q tests\test_public_synthetic_seed.py
```

`tests/test_public_synthetic_seed.py` 检查发票号、合成标记与私密夹具目录不存在。提交前检查：

```powershell
git status --ignored --short
```

应看到 `.env`、`data/` 等为 ignored，而工作区没有真实数据文件。

## 5. 处理真实数据时

- 优先只在本机运行。若需多人协作，使用受控内网与最小权限账号，不要直接把本地原型暴露到公网。
- 导出的 Excel、截图、日志和报告可能含真实经营数据，分享/提交流程（含 Issue、PR、Release）前要先脱敏。
- 外部智能助手相关令牌是一次性明文显示的凭据，只存哈希；不要把令牌、Cookie 或 `.env` 复制到对话/仓库/Issue。
