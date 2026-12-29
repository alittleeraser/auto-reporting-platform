-- 004: session revocation version + single M-project ledger cleanup.
-- Safe on fresh databases (guards) and on databases upgraded from an earlier baseline.
IF COL_LENGTH('dbo.app_user', 'department') IS NULL ALTER TABLE dbo.app_user ADD department NVARCHAR(80) NULL;
IF COL_LENGTH('dbo.app_user', 'job_title') IS NULL ALTER TABLE dbo.app_user ADD job_title NVARCHAR(80) NULL;
IF COL_LENGTH('dbo.app_user', 'is_active') IS NULL ALTER TABLE dbo.app_user ADD is_active BIT NOT NULL CONSTRAINT df_app_user_active_migration DEFAULT 1;
IF COL_LENGTH('dbo.app_user', 'updated_at') IS NULL ALTER TABLE dbo.app_user ADD updated_at DATETIME2(3) NULL;
IF COL_LENGTH('dbo.app_user', 'session_version') IS NULL ALTER TABLE dbo.app_user ADD session_version INT NOT NULL CONSTRAINT df_app_user_session_version DEFAULT 1;
GO
UPDATE dbo.app_user SET session_version = 1 WHERE session_version IS NULL;
GO

IF COL_LENGTH('dbo.manual_input_template', 'carry_forward') IS NULL ALTER TABLE dbo.manual_input_template ADD carry_forward BIT NOT NULL CONSTRAINT df_manual_input_carry_migration DEFAULT 0;
GO

-- The platform now serves only the M project (Entries NEW2021-NEW2026).
DELETE FROM dbo.ledger_table WHERE book_code <> N'M';
DELETE FROM dbo.ledger_book WHERE code <> N'M';
DELETE FROM dbo.public_variable_version WHERE code = N'pub_s_contract_liability_end';
DELETE FROM dbo.public_variable WHERE code = N'pub_s_contract_liability_end';
GO
