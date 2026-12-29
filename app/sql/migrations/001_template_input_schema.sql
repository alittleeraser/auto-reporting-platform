-- 手填值与手填结构绑定，避免草稿格式变化污染已发布版本的正式运行。
IF COL_LENGTH('dbo.template_input_value', 'schema_key') IS NULL
ALTER TABLE dbo.template_input_value ADD schema_key NVARCHAR(64) NOT NULL
    CONSTRAINT df_template_input_value_schema DEFAULT N'';
GO

-- 文本手填值允许最多 500 字符，原 NVARCHAR(64) 会截断/拒绝合法文本。
ALTER TABLE dbo.template_input_value ALTER COLUMN value NVARCHAR(500) NOT NULL;
GO

IF NOT EXISTS (
    SELECT 1
    FROM sys.index_columns ic
    INNER JOIN sys.indexes i ON i.object_id = ic.object_id AND i.index_id = ic.index_id
    INNER JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
    WHERE i.object_id = OBJECT_ID('dbo.template_input_value')
      AND i.is_primary_key = 1
      AND c.name = 'schema_key'
)
BEGIN
    IF OBJECT_ID('dbo.pk_template_input_value', 'PK') IS NOT NULL
        ALTER TABLE dbo.template_input_value DROP CONSTRAINT pk_template_input_value;
    ALTER TABLE dbo.template_input_value ADD CONSTRAINT pk_template_input_value
        PRIMARY KEY (template_code, period, cell_key, schema_key);
END
GO
