
-- ============================================================
-- Table: childquoted"]`
-- ============================================================

IF OBJECT_ID('[app''."`]]].[childquoted"]]`]', 'U') IS NOT NULL
    DROP TABLE [app'."`]]].[childquoted"]]`];
GO
CREATE TABLE [app'."`]]].[childquoted"]]`] (
    [id]                           BIGINT IDENTITY(7, -2) NOT NULL,
    [quoted"]]`]                   NVARCHAR(32) DEFAULT N'O''Reilly\path' + NCHAR(10) + N'GO' + NCHAR(10) + N'last' NOT NULL,
    [parent_id]                    TINYINT              NULL,
    [amount]                       DECIMAL(9,0) DEFAULT 1 NOT NULL,
    [instant]                      DATETIMEOFFSET(7)    NULL,
    [clock]                        TIME(3)              NULL,
    [ratio]                        REAL                 NULL,
    [flag]                         BIT                  NULL,
    [contents]                     VARBINARY(MAX)       NULL,
    CONSTRAINT [PK_childquoted"]]`] PRIMARY KEY ([id], [quoted"]]`]),
    CONSTRAINT [uq_childquoted"]]`_0] UNIQUE ([quoted"]]`], [parent_id]),
    CONSTRAINT [uq_childquoted"]]`_1] UNIQUE ([flag]),
    CONSTRAINT [ck_amount] CHECK ([amount] >= 0)
);
GO
ALTER TABLE [app'."`]]].[childquoted"]]`] ADD CONSTRAINT [ref_parent] FOREIGN KEY ([parent_id], [quoted"]]`]) REFERENCES [app'."`]]].[gen_parent] ([id], [quoted"]]`]);
GO

SET IDENTITY_INSERT [app'."`]]].[childquoted"]]`] ON;
GO

INSERT INTO [app'."`]]].[childquoted"]]`] ([id], [quoted"]]`], [parent_id], [amount], [instant], [clock], [ratio], [flag], [contents])
VALUES
  (7, N'one', 3, NULL, N'1970-01-01 00:00:00+00:00', N'00:00:00', 1.5, 1, 0xaa01);
GO

SET IDENTITY_INSERT [app'."`]]].[childquoted"]]`] OFF;
GO
