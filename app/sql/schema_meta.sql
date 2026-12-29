IF OBJECT_ID('dbo.app_user', 'U') IS NULL
CREATE TABLE dbo.app_user (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    username NVARCHAR(50) NOT NULL,
    password_hash NVARCHAR(300) NOT NULL,
    display_name NVARCHAR(80) NOT NULL,
    role NVARCHAR(20) NOT NULL,
    department NVARCHAR(80) NULL,
    job_title NVARCHAR(80) NULL,
    is_active BIT NOT NULL CONSTRAINT df_app_user_active DEFAULT 1,
    session_version INT NOT NULL CONSTRAINT df_app_user_session DEFAULT 1,
    updated_at DATETIME2(3) NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_app_user_username UNIQUE (username),
    CONSTRAINT ck_app_user_role CHECK (role IN ('admin', 'editor', 'viewer'))
);
GO

IF OBJECT_ID('dbo.data_source', 'U') IS NULL
CREATE TABLE dbo.data_source (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    code NVARCHAR(60) NOT NULL,
    name NVARCHAR(120) NOT NULL,
    kind NVARCHAR(30) NOT NULL DEFAULT 'sqlserver',
    server NVARCHAR(200) NOT NULL,
    database_name NVARCHAR(120) NOT NULL,
    driver NVARCHAR(120) NOT NULL,
    auth_mode NVARCHAR(20) NOT NULL DEFAULT 'trusted',
    username NVARCHAR(120) NULL,
    password_cipher NVARCHAR(MAX) NULL,
    description NVARCHAR(500) NULL,
    last_test_at DATETIME2(3) NULL,
    last_test_status NVARCHAR(20) NULL,
    last_test_message NVARCHAR(500) NULL,
    created_by NVARCHAR(80) NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_data_source_code UNIQUE (code),
    CONSTRAINT ck_data_source_auth CHECK (auth_mode IN ('trusted', 'sql'))
);
GO

IF OBJECT_ID('dbo.dataset_definition', 'U') IS NULL
CREATE TABLE dbo.dataset_definition (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    code NVARCHAR(80) NOT NULL,
    version INT NOT NULL,
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    spec_json NVARCHAR(MAX) NOT NULL,
    checksum CHAR(64) NOT NULL,
    status NVARCHAR(20) NOT NULL DEFAULT 'published',
    created_by NVARCHAR(80) NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_dataset_def_version UNIQUE (code, version)
);
GO

IF OBJECT_ID('dbo.report_definition', 'U') IS NULL
CREATE TABLE dbo.report_definition (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    code NVARCHAR(80) NOT NULL,
    version INT NOT NULL,
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    owner_name NVARCHAR(80) NOT NULL,
    dataset_code NVARCHAR(80) NOT NULL,
    dataset_version INT NOT NULL,
    spec_json NVARCHAR(MAX) NOT NULL,
    checksum CHAR(64) NOT NULL,
    status NVARCHAR(20) NOT NULL DEFAULT 'published',
    created_by NVARCHAR(80) NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_report_def_version UNIQUE (code, version)
);
GO

IF OBJECT_ID('dbo.manual_revision', 'U') IS NULL
CREATE TABLE dbo.manual_revision (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    period CHAR(7) NOT NULL,
    revision_no INT NOT NULL,
    note NVARCHAR(300) NULL,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_manual_revision UNIQUE (period, revision_no)
);
GO

IF OBJECT_ID('dbo.manual_target_value', 'U') IS NULL
CREATE TABLE dbo.manual_target_value (
    revision_id INT NOT NULL,
    project_code NVARCHAR(40) NOT NULL,
    target_amount_yuan DECIMAL(18,2) NOT NULL,
    CONSTRAINT pk_manual_target_value PRIMARY KEY (revision_id, project_code),
    CONSTRAINT fk_manual_target_revision FOREIGN KEY (revision_id) REFERENCES dbo.manual_revision(id),
    CONSTRAINT ck_manual_target_nonnegative CHECK (target_amount_yuan >= 0)
);
GO

IF OBJECT_ID('dbo.import_batch', 'U') IS NULL
CREATE TABLE dbo.import_batch (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    batch_no NVARCHAR(50) NOT NULL,
    template_code NVARCHAR(80) NOT NULL,
    template_version INT NOT NULL,
    period CHAR(7) NOT NULL,
    filename NVARCHAR(255) NOT NULL,
    stored_name NVARCHAR(255) NOT NULL,
    file_hash CHAR(64) NOT NULL,
    row_count INT NOT NULL,
    total_amount_yuan DECIMAL(18,2) NOT NULL,
    status NVARCHAR(20) NOT NULL DEFAULT 'accepted',
    uploaded_by NVARCHAR(80) NOT NULL,
    uploaded_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_import_batch_no UNIQUE (batch_no)
);
GO

IF OBJECT_ID('dbo.import_actual_value', 'U') IS NULL
CREATE TABLE dbo.import_actual_value (
    batch_id INT NOT NULL,
    row_no INT NOT NULL,
    project_code NVARCHAR(40) NOT NULL,
    period CHAR(7) NOT NULL,
    actual_amount_yuan DECIMAL(18,2) NOT NULL,
    remark NVARCHAR(200) NULL,
    CONSTRAINT pk_import_actual_value PRIMARY KEY (batch_id, row_no),
    CONSTRAINT fk_import_actual_batch FOREIGN KEY (batch_id) REFERENCES dbo.import_batch(id),
    CONSTRAINT ck_import_actual_nonnegative CHECK (actual_amount_yuan >= 0)
);
GO

IF OBJECT_ID('dbo.report_run', 'U') IS NULL
CREATE TABLE dbo.report_run (
    id NVARCHAR(40) NOT NULL PRIMARY KEY,
    report_code NVARCHAR(80) NOT NULL,
    report_version INT NOT NULL,
    dataset_code NVARCHAR(80) NOT NULL,
    dataset_version INT NOT NULL,
    params_json NVARCHAR(MAX) NOT NULL,
    input_versions_json NVARCHAR(MAX) NULL,
    status NVARCHAR(20) NOT NULL,
    started_at DATETIME2(3) NOT NULL,
    finished_at DATETIME2(3) NULL,
    duration_ms INT NULL,
    row_count INT NULL,
    created_by NVARCHAR(80) NOT NULL,
    error_code NVARCHAR(80) NULL,
    error_message NVARCHAR(800) NULL,
    CONSTRAINT ck_report_run_status CHECK (status IN ('running', 'success', 'failed'))
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_report_run_started' AND object_id = OBJECT_ID('dbo.report_run'))
CREATE INDEX ix_report_run_started ON dbo.report_run(started_at DESC);
GO

IF OBJECT_ID('dbo.run_step', 'U') IS NULL
CREATE TABLE dbo.run_step (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    run_id NVARCHAR(40) NOT NULL,
    seq INT NOT NULL,
    step_id NVARCHAR(80) NOT NULL,
    title NVARCHAR(160) NOT NULL,
    operator NVARCHAR(50) NOT NULL,
    input_rows INT NULL,
    output_rows INT NULL,
    duration_ms INT NOT NULL,
    message NVARCHAR(500) NULL,
    status NVARCHAR(20) NOT NULL DEFAULT 'success',
    CONSTRAINT fk_run_step_run FOREIGN KEY (run_id) REFERENCES dbo.report_run(id)
);
GO

IF OBJECT_ID('dbo.run_result', 'U') IS NULL
CREATE TABLE dbo.run_result (
    run_id NVARCHAR(40) NOT NULL PRIMARY KEY,
    result_json NVARCHAR(MAX) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT fk_run_result_run FOREIGN KEY (run_id) REFERENCES dbo.report_run(id)
);
GO

-- ---------------------------------------------------------------------------
-- 表样首版：公共变量、固定网格报表模板、模板运行与正式结果
-- ---------------------------------------------------------------------------

IF OBJECT_ID('dbo.public_variable', 'U') IS NULL
CREATE TABLE dbo.public_variable (
    code NVARCHAR(80) NOT NULL PRIMARY KEY,
    current_version INT NOT NULL,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

IF OBJECT_ID('dbo.public_variable_version', 'U') IS NULL
CREATE TABLE dbo.public_variable_version (
    code NVARCHAR(80) NOT NULL,
    version INT NOT NULL,
    name NVARCHAR(120) NOT NULL,
    description NVARCHAR(500) NULL,
    expression NVARCHAR(1200) NOT NULL,
    format NVARCHAR(30) NOT NULL,
    value_type NVARCHAR(20) NOT NULL DEFAULT 'number',
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT pk_public_variable_version PRIMARY KEY (code, version),
    CONSTRAINT fk_public_variable_version_head FOREIGN KEY (code) REFERENCES dbo.public_variable(code)
);
GO

IF OBJECT_ID('dbo.worksheet_template', 'U') IS NULL
CREATE TABLE dbo.worksheet_template (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    code NVARCHAR(80) NOT NULL,
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    owner_name NVARCHAR(80) NOT NULL,
    draft_json NVARCHAR(MAX) NOT NULL,
    draft_revision INT NOT NULL DEFAULT 1,
    draft_updated_by NVARCHAR(80) NOT NULL,
    draft_updated_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    published_version INT NULL,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_worksheet_template_code UNIQUE (code)
);
GO

IF OBJECT_ID('dbo.worksheet_template_version', 'U') IS NULL
CREATE TABLE dbo.worksheet_template_version (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    template_id INT NOT NULL,
    version INT NOT NULL,
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    spec_json NVARCHAR(MAX) NOT NULL,
    checksum CHAR(64) NOT NULL,
    published_by NVARCHAR(80) NOT NULL,
    published_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_worksheet_template_version UNIQUE (template_id, version),
    CONSTRAINT fk_worksheet_template_version_head FOREIGN KEY (template_id) REFERENCES dbo.worksheet_template(id)
);
GO

IF OBJECT_ID('dbo.template_input_value', 'U') IS NULL
CREATE TABLE dbo.template_input_value (
    template_code NVARCHAR(80) NOT NULL,
    period NVARCHAR(7) NOT NULL,
    cell_key NVARCHAR(20) NOT NULL,
    value NVARCHAR(64) NOT NULL,
    updated_by NVARCHAR(80) NULL,
    updated_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT pk_template_input_value PRIMARY KEY (template_code, period, cell_key),
    CONSTRAINT fk_template_input_value_template FOREIGN KEY (template_code) REFERENCES dbo.worksheet_template(code)
);
GO

IF OBJECT_ID('dbo.template_run', 'U') IS NULL
CREATE TABLE dbo.template_run (
    id NVARCHAR(48) NOT NULL PRIMARY KEY,
    template_code NVARCHAR(80) NOT NULL,
    template_version INT NOT NULL,
    period CHAR(7) NOT NULL,
    status NVARCHAR(20) NOT NULL,
    started_at DATETIME2(3) NOT NULL,
    finished_at DATETIME2(3) NULL,
    duration_ms INT NULL,
    created_by NVARCHAR(80) NOT NULL,
    error_code NVARCHAR(80) NULL,
    error_message NVARCHAR(800) NULL,
    CONSTRAINT ck_template_run_status CHECK (status IN ('running', 'success', 'failed'))
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_template_run_started' AND object_id = OBJECT_ID('dbo.template_run'))
CREATE INDEX ix_template_run_started ON dbo.template_run(started_at DESC);
GO

IF OBJECT_ID('dbo.template_result', 'U') IS NULL
CREATE TABLE dbo.template_result (
    run_id NVARCHAR(48) NOT NULL PRIMARY KEY,
    result_json NVARCHAR(MAX) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT fk_template_result_run FOREIGN KEY (run_id) REFERENCES dbo.template_run(id)
);
GO

-- ---------------------------------------------------------------------------
-- 凭证账簿 / 科目余额语义模型：显式登记账套与年度表，不自动发现未审核表
-- ---------------------------------------------------------------------------

IF OBJECT_ID('dbo.ledger_book', 'U') IS NULL
CREATE TABLE dbo.ledger_book (
    code NVARCHAR(20) NOT NULL PRIMARY KEY,
    name NVARCHAR(160) NOT NULL,
    source_code NVARCHAR(60) NOT NULL,
    description NVARCHAR(500) NULL,
    is_active BIT NOT NULL DEFAULT 1,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

IF OBJECT_ID('dbo.ledger_table', 'U') IS NULL
CREATE TABLE dbo.ledger_table (
    book_code NVARCHAR(20) NOT NULL,
    table_name NVARCHAR(128) NOT NULL,
    source_year INT NOT NULL,
    ordinal INT NOT NULL,
    is_active BIT NOT NULL DEFAULT 1,
    registered_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT pk_ledger_table PRIMARY KEY (book_code, table_name),
    CONSTRAINT fk_ledger_table_book FOREIGN KEY (book_code) REFERENCES dbo.ledger_book(code)
);
GO

-- ---------------------------------------------------------------------------
-- 项目工作区（阶段一/二）：工作区成员、项目输入表、Excel 导入批次
-- ---------------------------------------------------------------------------

IF OBJECT_ID('dbo.project_workspace', 'U') IS NULL
CREATE TABLE dbo.project_workspace (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    code NVARCHAR(50) NOT NULL UNIQUE,
    name NVARCHAR(120) NOT NULL,
    description NVARCHAR(500) NULL,
    owner_name NVARCHAR(80) NOT NULL,
    is_default BIT NOT NULL DEFAULT 0,
    funding_enabled BIT NOT NULL DEFAULT 0,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

IF COL_LENGTH('dbo.project_workspace', 'funding_enabled') IS NULL
ALTER TABLE dbo.project_workspace ADD funding_enabled BIT NOT NULL CONSTRAINT df_project_workspace_funding DEFAULT 0;
GO

IF OBJECT_ID('dbo.project_workspace_member', 'U') IS NULL
CREATE TABLE dbo.project_workspace_member (
    workspace_id INT NOT NULL,
    username NVARCHAR(80) NOT NULL,
    role NVARCHAR(20) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT pk_project_workspace_member PRIMARY KEY (workspace_id, username),
    CONSTRAINT ck_project_workspace_member_role CHECK (role IN ('owner', 'editor', 'viewer')),
    CONSTRAINT fk_project_workspace_member_ws FOREIGN KEY (workspace_id) REFERENCES dbo.project_workspace(id)
);
GO

IF COL_LENGTH('dbo.worksheet_template', 'workspace_id') IS NULL
ALTER TABLE dbo.worksheet_template ADD workspace_id INT NULL;
GO

IF COL_LENGTH('dbo.public_variable', 'workspace_id') IS NULL
ALTER TABLE dbo.public_variable ADD workspace_id INT NULL;
GO

IF OBJECT_ID('dbo.project_input_table', 'U') IS NULL
CREATE TABLE dbo.project_input_table (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    workspace_id INT NOT NULL,
    code NVARCHAR(60) NOT NULL,
    name NVARCHAR(120) NOT NULL,
    description NVARCHAR(500) NULL,
    carry_forward BIT NOT NULL CONSTRAINT df_project_input_carry DEFAULT 0,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_project_input_table UNIQUE (workspace_id, code),
    CONSTRAINT fk_project_input_table_ws FOREIGN KEY (workspace_id) REFERENCES dbo.project_workspace(id)
);
GO

IF OBJECT_ID('dbo.project_input_field', 'U') IS NULL
CREATE TABLE dbo.project_input_field (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    table_id INT NOT NULL,
    code NVARCHAR(60) NOT NULL,
    name NVARCHAR(120) NOT NULL,
    unit NVARCHAR(30) NULL,
    format NVARCHAR(20) NOT NULL DEFAULT 'number2',
    sort_order INT NOT NULL DEFAULT 0,
    CONSTRAINT uq_project_input_field UNIQUE (table_id, code),
    CONSTRAINT uq_project_input_field_name UNIQUE (table_id, name),
    CONSTRAINT fk_project_input_field_table FOREIGN KEY (table_id) REFERENCES dbo.project_input_table(id)
);
GO

IF OBJECT_ID('dbo.project_input_value', 'U') IS NULL
CREATE TABLE dbo.project_input_value (
    field_id INT NOT NULL,
    period NVARCHAR(7) NOT NULL,
    value NVARCHAR(64) NOT NULL,
    updated_by NVARCHAR(80) NULL,
    updated_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT pk_project_input_value PRIMARY KEY (field_id, period),
    CONSTRAINT fk_project_input_value_field FOREIGN KEY (field_id) REFERENCES dbo.project_input_field(id)
);
GO

IF OBJECT_ID('dbo.project_import_batch', 'U') IS NULL
CREATE TABLE dbo.project_import_batch (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    workspace_id INT NOT NULL,
    table_id INT NOT NULL,
    filename NVARCHAR(260) NOT NULL,
    file_hash CHAR(64) NOT NULL,
    period_from NVARCHAR(7) NULL,
    period_to NVARCHAR(7) NULL,
    row_count INT NOT NULL,
    status NVARCHAR(20) NOT NULL DEFAULT 'success',
    message NVARCHAR(500) NULL,
    payload_json NVARCHAR(MAX) NULL,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT fk_project_import_batch_ws FOREIGN KEY (workspace_id) REFERENCES dbo.project_workspace(id),
    CONSTRAINT fk_project_import_batch_table FOREIGN KEY (table_id) REFERENCES dbo.project_input_table(id)
);
GO

IF OBJECT_ID('dbo.funding_snapshot', 'U') IS NULL
CREATE TABLE dbo.funding_snapshot (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    workspace_id INT NOT NULL,
    filename NVARCHAR(260) NOT NULL,
    file_hash CHAR(64) NOT NULL,
    source_sheet NVARCHAR(80) NOT NULL,
    period_from NVARCHAR(7) NULL,
    period_to NVARCHAR(7) NULL,
    period_count INT NOT NULL,
    metric_count INT NOT NULL,
    imported_by NVARCHAR(80) NOT NULL,
    imported_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT fk_funding_snapshot_ws FOREIGN KEY (workspace_id) REFERENCES dbo.project_workspace(id)
);
GO

IF OBJECT_ID('dbo.funding_fact', 'U') IS NULL
CREATE TABLE dbo.funding_fact (
    workspace_id INT NOT NULL,
    period NVARCHAR(7) NOT NULL,
    metric NVARCHAR(120) NOT NULL,
    current_value NVARCHAR(80) NULL,
    cumulative_value NVARCHAR(80) NULL,
    snapshot_id INT NOT NULL,
    CONSTRAINT pk_funding_fact PRIMARY KEY (workspace_id, period, metric),
    CONSTRAINT fk_funding_fact_snapshot FOREIGN KEY (snapshot_id) REFERENCES dbo.funding_snapshot(id)
);
GO

-- ---------------------------------------------------------------------------
-- 收业主款：全局原币收款事实；派生列在视图中计算，不落物理列
-- ---------------------------------------------------------------------------
IF OBJECT_ID('dbo.owner_collection_invoice', 'U') IS NULL
CREATE TABLE dbo.owner_collection_invoice (
    invoice_no NVARCHAR(64) NOT NULL PRIMARY KEY,
    seq INT NOT NULL,
    source_row_no INT NULL,
    source_document NVARCHAR(260) NULL,
    confirm_date DATE NOT NULL,
    receipt_date DATE NULL,
    confirm_rate_frozen DECIMAL(18,10) NULL,
    receipt_rate_frozen DECIMAL(18,10) NULL,
    historical_rate DECIMAL(18,10) NULL,
    vat_rate DECIMAL(18,10) NOT NULL,
    retention_rate DECIMAL(18,10) NOT NULL,
    prepay_ratio DECIMAL(18,10) NULL,
    confirmed_gross_rub DECIMAL(28,6) NOT NULL,
    owner_fine_rub DECIMAL(28,6) NOT NULL CONSTRAINT df_owner_collection_fine DEFAULT 0,
    makeup_prepay_offset_rub DECIMAL(28,6) NOT NULL CONSTRAINT df_owner_collection_makeup DEFAULT 0,
    contract_addendum_date DATE NULL,
    contract_name NVARCHAR(200) NULL,
    signing_rate DECIMAL(18,10) NULL,
    new_contract_rub DECIMAL(28,6) NULL,
    reported_vat_rub DECIMAL(28,6) NULL,
    reported_net_confirmed_rub DECIMAL(28,6) NULL,
    reported_retention_rub DECIMAL(28,6) NULL,
    reported_received_principal_rub DECIMAL(28,6) NULL,
    reported_prepay_offset1_rub DECIMAL(28,6) NULL,
    reported_prepay_offset2_rub DECIMAL(28,6) NULL,
    reported_prepay_offset3_rub DECIMAL(28,6) NULL,
    reported_received_net_rub DECIMAL(28,6) NULL,
    reported_received_vat_rub DECIMAL(28,6) NULL,
    reported_received_gross_rub DECIMAL(28,6) NULL,
    created_at DATETIME2(3) NOT NULL CONSTRAINT df_owner_collection_created DEFAULT SYSUTCDATETIME(),
    updated_at DATETIME2(3) NOT NULL CONSTRAINT df_owner_collection_updated DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_owner_collection_seq UNIQUE (seq)
);
GO

IF COL_LENGTH('dbo.owner_collection_invoice', 'source_document') IS NULL
ALTER TABLE dbo.owner_collection_invoice ADD source_document NVARCHAR(260) NULL;
GO

IF OBJECT_ID('dbo.vw_owner_collection_invoice_calc', 'V') IS NOT NULL
DROP VIEW dbo.vw_owner_collection_invoice_calc;
GO

CREATE VIEW dbo.vw_owner_collection_invoice_calc AS
WITH k AS (
    SELECT i.*,
        CASE WHEN i.vat_rate IS NULL OR i.vat_rate = 0 THEN CAST(0 AS DECIMAL(28,6))
             ELSE ROUND(i.confirmed_gross_rub / (1 / i.vat_rate + 1), 2) END AS calc_vat
    FROM dbo.owner_collection_invoice i
), v1 AS (
    SELECT k.*,
        COALESCE(k.reported_vat_rub, k.calc_vat) AS eff_vat,
        COALESCE(k.reported_net_confirmed_rub, k.confirmed_gross_rub - COALESCE(k.reported_vat_rub, k.calc_vat)) AS eff_net
    FROM k
), v2 AS (
    SELECT v1.*,
        COALESCE(v1.reported_retention_rub, ROUND(v1.eff_net * v1.retention_rate, 2)) AS eff_retention,
        COALESCE(v1.reported_prepay_offset1_rub,
            CASE WHEN v1.prepay_ratio > 0 THEN ROUND(v1.eff_net * v1.prepay_ratio, 2) ELSE CAST(0 AS DECIMAL(28,6)) END) AS eff_prepay1,
        COALESCE(v1.reported_prepay_offset2_rub, CAST(0 AS DECIMAL(28,6))) AS eff_prepay2,
        COALESCE(v1.reported_prepay_offset3_rub, CAST(0 AS DECIMAL(28,6))) AS eff_prepay3
    FROM v1
), v3 AS (
    SELECT v2.*,
        COALESCE(v2.reported_received_principal_rub, v2.eff_net - v2.eff_retention) AS eff_received_principal
    FROM v2
), v4 AS (
    SELECT v3.*,
        COALESCE(v3.reported_received_net_rub,
            v3.eff_received_principal - v3.eff_prepay1 - v3.eff_prepay2 - v3.eff_prepay3 - v3.makeup_prepay_offset_rub) AS eff_received_net,
        ROUND(v3.owner_fine_rub * v3.receipt_rate_frozen, 2) AS owner_fine_calc_cny
    FROM v3
), v5 AS (
    SELECT v4.*,
        COALESCE(v4.reported_received_vat_rub, ROUND(v4.eff_received_net * v4.vat_rate, 2)) AS eff_received_vat
    FROM v4
)
SELECT v5.*,
    COALESCE(v5.reported_received_gross_rub, v5.eff_received_net + v5.eff_received_vat - v5.owner_fine_rub) AS eff_received_gross,
    ROUND(v5.eff_received_net * v5.confirm_rate_frozen, 2) AS calc_contract_asset_rub,
    ROUND(v5.eff_net * v5.confirm_rate_frozen, 2) AS calc_ar_engineering_rub,
    ROUND(v5.confirmed_gross_rub * v5.confirm_rate_frozen, 2) AS calc_ar_gross_rub,
    v5.owner_fine_calc_cny AS calc_other_deduction2_cny
FROM v5;
GO

-- ---------------------------------------------------------------------------
-- 全局资金情况月报：资金数据属于全局共享语义模型，不再挂在某个工作区
-- ---------------------------------------------------------------------------
IF OBJECT_ID('dbo.global_funding_snapshot', 'U') IS NULL
CREATE TABLE dbo.global_funding_snapshot (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    filename NVARCHAR(260) NOT NULL,
    file_hash CHAR(64) NOT NULL,
    source_sheet NVARCHAR(80) NOT NULL,
    period_from NVARCHAR(7) NULL,
    period_to NVARCHAR(7) NULL,
    period_count INT NOT NULL,
    metric_count INT NOT NULL,
    imported_by NVARCHAR(80) NOT NULL,
    imported_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

IF OBJECT_ID('dbo.global_funding_fact', 'U') IS NULL
CREATE TABLE dbo.global_funding_fact (
    period NVARCHAR(7) NOT NULL,
    metric NVARCHAR(120) NOT NULL,
    current_value NVARCHAR(80) NULL,
    cumulative_value NVARCHAR(80) NULL,
    snapshot_id INT NOT NULL,
    CONSTRAINT pk_global_funding_fact PRIMARY KEY (period, metric),
    CONSTRAINT fk_global_funding_fact_snapshot FOREIGN KEY (snapshot_id) REFERENCES dbo.global_funding_snapshot(id)
);
GO

-- ---------------------------------------------------------------------------
-- 工作区输出资产（与固定网格表样并列的第二种输出形态）：递增台账
-- 仅保存定义；行数据由注册的生成器按期间从语义事实生成，不复制历史行。
-- ---------------------------------------------------------------------------
IF OBJECT_ID('dbo.workspace_ledger_report', 'U') IS NULL
CREATE TABLE dbo.workspace_ledger_report (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    workspace_id INT NOT NULL,
    code NVARCHAR(80) NOT NULL,
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    generator_key NVARCHAR(80) NOT NULL,
    row_rule NVARCHAR(400) NULL,
    template_file NVARCHAR(260) NULL,
    columns_json NVARCHAR(MAX) NULL,
    rules_json NVARCHAR(MAX) NULL,
    enabled BIT NOT NULL CONSTRAINT df_workspace_ledger_enabled DEFAULT 1,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_workspace_ledger_report UNIQUE (workspace_id, code),
    CONSTRAINT fk_workspace_ledger_workspace FOREIGN KEY (workspace_id) REFERENCES dbo.project_workspace(id)
);
GO

IF OBJECT_ID('dbo.manual_input_template', 'U') IS NULL
CREATE TABLE dbo.manual_input_template (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    code NVARCHAR(80) NOT NULL UNIQUE,
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    rows_json NVARCHAR(MAX) NOT NULL,
    columns_json NVARCHAR(MAX) NOT NULL,
    builtin BIT NOT NULL CONSTRAINT df_manual_input_builtin DEFAULT 0,
    carry_forward BIT NOT NULL CONSTRAINT df_manual_input_carry DEFAULT 0,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF OBJECT_ID('dbo.manual_input_value', 'U') IS NULL
CREATE TABLE dbo.manual_input_value (
    template_id INT NOT NULL,
    period NVARCHAR(7) NOT NULL,
    row_code NVARCHAR(80) NOT NULL,
    col_code NVARCHAR(80) NOT NULL,
    value NVARCHAR(400) NULL,
    updated_by NVARCHAR(80) NOT NULL,
    updated_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT pk_manual_input_value PRIMARY KEY (template_id, period, row_code, col_code),
    CONSTRAINT fk_manual_input_value_template FOREIGN KEY (template_id) REFERENCES dbo.manual_input_template(id)
);
GO

-- 外部 MCP 接入治理：访问令牌只存哈希；提案独立于任何模型或会话；每次工具调用留审计。
IF OBJECT_ID('dbo.mcp_access_token', 'U') IS NULL
CREATE TABLE dbo.mcp_access_token (
    id NVARCHAR(36) NOT NULL PRIMARY KEY,
    user_id INT NOT NULL,
    username NVARCHAR(50) NOT NULL,
    name NVARCHAR(100) NOT NULL,
    token_prefix NVARCHAR(24) NOT NULL,
    token_hash CHAR(64) NOT NULL UNIQUE,
    scopes NVARCHAR(80) NOT NULL,
    expires_at DATETIME2(3) NULL,
    revoked_at DATETIME2(3) NULL,
    last_used_at DATETIME2(3) NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

IF OBJECT_ID('dbo.mcp_proposal', 'U') IS NULL
CREATE TABLE dbo.mcp_proposal (
    id NVARCHAR(36) NOT NULL PRIMARY KEY,
    user_id INT NOT NULL,
    username NVARCHAR(50) NOT NULL,
    display_name NVARCHAR(80) NULL,
    token_id NVARCHAR(36) NULL,
    client_name NVARCHAR(120) NULL,
    client_version NVARCHAR(40) NULL,
    tool_name NVARCHAR(80) NOT NULL,
    action NVARCHAR(40) NOT NULL,
    title NVARCHAR(200) NOT NULL,
    summary NVARCHAR(1000) NULL,
    target_workspace_id INT NULL,
    payload_json NVARCHAR(MAX) NOT NULL,
    preview_json NVARCHAR(MAX) NULL,
    payload_hash CHAR(64) NOT NULL,
    status NVARCHAR(20) NOT NULL DEFAULT 'pending',
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    expires_at DATETIME2(3) NOT NULL,
    confirmed_by NVARCHAR(80) NULL,
    confirmed_at DATETIME2(3) NULL,
    execution_json NVARCHAR(MAX) NULL,
    error_message NVARCHAR(1000) NULL
);
GO

IF OBJECT_ID('dbo.mcp_audit_log', 'U') IS NULL
CREATE TABLE dbo.mcp_audit_log (
    id BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    token_id NVARCHAR(36) NULL,
    user_id INT NOT NULL,
    username NVARCHAR(50) NOT NULL,
    display_name NVARCHAR(80) NULL,
    client_name NVARCHAR(120) NULL,
    client_version NVARCHAR(40) NULL,
    method NVARCHAR(80) NOT NULL,
    tool_name NVARCHAR(80) NULL,
    arguments_json NVARCHAR(MAX) NULL,
    ok BIT NOT NULL,
    duration_ms INT NOT NULL DEFAULT 0,
    result_bytes INT NOT NULL DEFAULT 0,
    error_code NVARCHAR(80) NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

IF COL_LENGTH('dbo.workspace_ledger_report', 'columns_json') IS NULL
ALTER TABLE dbo.workspace_ledger_report ADD columns_json NVARCHAR(MAX) NULL;
GO
IF COL_LENGTH('dbo.workspace_ledger_report', 'rules_json') IS NULL
ALTER TABLE dbo.workspace_ledger_report ADD rules_json NVARCHAR(MAX) NULL;
GO
