IF OBJECT_ID('dbo.project_master', 'U') IS NULL
CREATE TABLE dbo.project_master (
    project_code NVARCHAR(40) NOT NULL PRIMARY KEY,
    project_name NVARCHAR(160) NOT NULL,
    sector_code NVARCHAR(20) NOT NULL,
    sector_name NVARCHAR(80) NOT NULL,
    manager_name NVARCHAR(60) NOT NULL,
    contract_amount_yuan DECIMAL(18,2) NOT NULL,
    is_active BIT NOT NULL DEFAULT 1,
    updated_at DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
