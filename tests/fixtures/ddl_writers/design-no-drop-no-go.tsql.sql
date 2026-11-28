-- Schema design 'frozen fixture' (3nf)

-- relation child: childquoted"]`
CREATE TABLE [childquoted"]]`] (
    [id]                           BIGINT               NOT NULL,
    [quoted"]]`]                   NVARCHAR(32)         NOT NULL,
    [parent_id]                    BIGINT               NOT NULL,
    [description]                  NVARCHAR(MAX)        NULL,
    [wide]                         NVARCHAR(MAX)        NULL,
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

-- relation: parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名
CREATE TABLE [parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] (
    [id]                           BIGINT               NOT NULL,
    [quoted"]]`]                   NVARCHAR(32)         NOT NULL,
    CONSTRAINT [PK_parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] PRIMARY KEY ([id], [quoted"]]`])
);

-- foreign keys
ALTER TABLE [childquoted"]]`] ADD CONSTRAINT [FK_childquoted"]]`_parent_id_quoted"]]`] FOREIGN KEY ([parent_id], [quoted"]]`]) REFERENCES [parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] ([id], [quoted"]]`]);
ALTER TABLE [childquoted"]]`] ADD CONSTRAINT [FK_childquoted"]]`_parent_id] FOREIGN KEY ([parent_id]) REFERENCES [childquoted"]]`] ([id]);
