-- 运行记录保存当时的工作区与手填结构指纹，快照可解释、权限可追溯。
IF COL_LENGTH('dbo.template_run', 'workspace_id') IS NULL
ALTER TABLE dbo.template_run ADD workspace_id INT NULL;
GO

IF COL_LENGTH('dbo.template_run', 'input_schema_key') IS NULL
ALTER TABLE dbo.template_run ADD input_schema_key NVARCHAR(64) NULL;
GO

UPDATE r
SET r.workspace_id = t.workspace_id
FROM dbo.template_run r
INNER JOIN dbo.worksheet_template t ON t.code = r.template_code
WHERE r.workspace_id IS NULL;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = 'ix_template_run_workspace' AND object_id = OBJECT_ID('dbo.template_run')
)
CREATE INDEX ix_template_run_workspace ON dbo.template_run(workspace_id, started_at DESC);
GO
