-- 上下文表样：可版本化 Dataset、变更日志、上下文表样及运行快照。
IF OBJECT_ID('dbo.dataset', 'U') IS NULL
CREATE TABLE dbo.dataset (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    workspace_id INT NULL,
    code NVARCHAR(80) NOT NULL,
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    primary_key NVARCHAR(80) NOT NULL,
    fields_json NVARCHAR(MAX) NOT NULL,
    current_version INT NOT NULL DEFAULT 0,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    updated_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_dataset_code UNIQUE (code),
    CONSTRAINT fk_dataset_workspace FOREIGN KEY (workspace_id) REFERENCES dbo.project_workspace(id)
);
GO

IF OBJECT_ID('dbo.dataset_version', 'U') IS NULL
CREATE TABLE dbo.dataset_version (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    dataset_id INT NOT NULL,
    version INT NOT NULL,
    source_type NVARCHAR(20) NOT NULL,
    filename NVARCHAR(260) NULL,
    file_hash CHAR(64) NULL,
    note NVARCHAR(500) NULL,
    added_count INT NOT NULL DEFAULT 0,
    updated_count INT NOT NULL DEFAULT 0,
    unchanged_count INT NOT NULL DEFAULT 0,
    deleted_count INT NOT NULL DEFAULT 0,
    row_count INT NOT NULL DEFAULT 0,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_dataset_version UNIQUE (dataset_id, version),
    CONSTRAINT fk_dataset_version_dataset FOREIGN KEY (dataset_id) REFERENCES dbo.dataset(id),
    CONSTRAINT ck_dataset_version_positive CHECK (version > 0)
);
GO

IF OBJECT_ID('dbo.dataset_row_change', 'U') IS NULL
CREATE TABLE dbo.dataset_row_change (
    id BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    dataset_id INT NOT NULL,
    version INT NOT NULL,
    row_key NVARCHAR(160) NOT NULL,
    operation NVARCHAR(12) NOT NULL,
    data_json NVARCHAR(MAX) NULL,
    CONSTRAINT uq_dataset_row_change UNIQUE (dataset_id, version, row_key),
    CONSTRAINT fk_dataset_row_change_dataset FOREIGN KEY (dataset_id) REFERENCES dbo.dataset(id),
    CONSTRAINT fk_dataset_row_change_version FOREIGN KEY (dataset_id, version) REFERENCES dbo.dataset_version(dataset_id, version),
    CONSTRAINT ck_dataset_row_change_op CHECK (operation IN ('upsert', 'delete'))
);
GO

IF OBJECT_ID('dbo.context_template', 'U') IS NULL
CREATE TABLE dbo.context_template (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    workspace_id INT NOT NULL,
    code NVARCHAR(80) NOT NULL,
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    dataset_code NVARCHAR(80) NOT NULL,
    draft_json NVARCHAR(MAX) NOT NULL,
    draft_revision INT NOT NULL DEFAULT 1,
    draft_updated_by NVARCHAR(80) NOT NULL,
    draft_updated_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    published_version INT NULL,
    created_by NVARCHAR(80) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_context_template_code UNIQUE (code),
    CONSTRAINT fk_context_template_workspace FOREIGN KEY (workspace_id) REFERENCES dbo.project_workspace(id)
);
GO

IF OBJECT_ID('dbo.context_template_version', 'U') IS NULL
CREATE TABLE dbo.context_template_version (
    id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    template_id INT NOT NULL,
    version INT NOT NULL,
    spec_json NVARCHAR(MAX) NOT NULL,
    checksum CHAR(64) NOT NULL,
    published_by NVARCHAR(80) NOT NULL,
    published_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_context_template_version UNIQUE (template_id, version),
    CONSTRAINT fk_context_template_version_head FOREIGN KEY (template_id) REFERENCES dbo.context_template(id)
);
GO

IF OBJECT_ID('dbo.context_run', 'U') IS NULL
CREATE TABLE dbo.context_run (
    id NVARCHAR(48) NOT NULL PRIMARY KEY,
    template_code NVARCHAR(80) NOT NULL,
    template_version INT NOT NULL,
    period CHAR(7) NOT NULL,
    dataset_code NVARCHAR(80) NOT NULL,
    dataset_version INT NOT NULL,
    status NVARCHAR(20) NOT NULL,
    started_at DATETIME2(3) NOT NULL,
    finished_at DATETIME2(3) NULL,
    duration_ms INT NULL,
    created_by NVARCHAR(80) NOT NULL,
    error_code NVARCHAR(80) NULL,
    error_message NVARCHAR(800) NULL,
    CONSTRAINT ck_context_run_status CHECK (status IN ('running', 'success', 'failed'))
);
GO

IF OBJECT_ID('dbo.context_result', 'U') IS NULL
CREATE TABLE dbo.context_result (
    run_id NVARCHAR(48) NOT NULL PRIMARY KEY,
    result_json NVARCHAR(MAX) NOT NULL,
    created_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT fk_context_result_run FOREIGN KEY (run_id) REFERENCES dbo.context_run(id)
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_context_run_template_started' AND object_id = OBJECT_ID('dbo.context_run'))
CREATE INDEX ix_context_run_template_started ON dbo.context_run(template_code, started_at DESC);
GO
