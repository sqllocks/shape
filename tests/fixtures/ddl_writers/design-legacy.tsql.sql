-- Schema design 'frozen fixture' (3nf)

-- relation child: childquoted"]`
IF OBJECT_ID('[app''."`]]].[childquoted"]]`]', 'U') IS NOT NULL
    DROP TABLE [app'."`]]].[childquoted"]]`];
GO
CREATE TABLE [app'."`]]].[childquoted"]]`] (
    [id]                           BIGINT               NOT NULL,
    [quoted"]]`]                   NVARCHAR(32)         NOT NULL,
    [parent_id]                    BIGINT               NOT NULL,
    [description]                  NVARCHAR(255)        NULL,
    [wide]                         NVARCHAR(8001)       NULL,
    [amount]                       DECIMAL(18,2)        NULL,
    [count]                        DECIMAL(9,0)         NULL,
    [instant]                      DATETIME2            NULL,
    [flag]                         BIT                  NULL,
    [token]                        UNIQUEIDENTIFIER     NULL,
    [ratio]                        FLOAT                NULL,
    [day]                          DATE                 NULL,
    [clock]                        TIME                 NULL,
    [contents]                     VARBINARY(MAX)       NULL,
    CONSTRAINT [PK_childquoted"]]`] PRIMARY KEY ([id], [quoted"]]`])
);
GO

-- relation: parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名
IF OBJECT_ID('[app''."`]]].[parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名]', 'U') IS NOT NULL
    DROP TABLE [app'."`]]].[parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名];
GO
CREATE TABLE [app'."`]]].[parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] (
    [id]                           BIGINT               NOT NULL,
    [quoted"]]`]                   NVARCHAR(32)         NOT NULL,
    CONSTRAINT [PK_parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] PRIMARY KEY ([id], [quoted"]]`])
);
GO

-- foreign keys
ALTER TABLE [app'."`]]].[childquoted"]]`] ADD CONSTRAINT [FK_childquoted"]]`_parent_id_quoted"]]`] FOREIGN KEY ([parent_id], [quoted"]]`]) REFERENCES [app'."`]]].[parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] ([id], [quoted"]]`]);
GO
ALTER TABLE [app'."`]]].[childquoted"]]`] ADD CONSTRAINT [FK_childquoted"]]`_parent_id] FOREIGN KEY ([parent_id]) REFERENCES [app'."`]]].[childquoted"]]`] ([id]);
GO
