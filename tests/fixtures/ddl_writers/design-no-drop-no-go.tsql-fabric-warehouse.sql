-- Schema design 'frozen fixture' (3nf)

-- relation child: childquoted"]`
-- NOTE: Fabric Warehouse does not enforce PRIMARY KEY constraints;
-- [id], [quoted"]]`] is the logical primary key.
CREATE TABLE [childquoted"]]`] (
    [id]                           BIGINT               NOT NULL,
    [quoted"]]`]                   VARCHAR(32)          NOT NULL,
    [parent_id]                    BIGINT               NOT NULL,
    [description]                  VARCHAR(MAX)         NULL,
    [wide]                         VARCHAR(MAX)         NULL,
    [amount]                       DECIMAL(18,2)        NULL,
    [count]                        DECIMAL(9,0)         NULL,
    [instant]                      DATETIME2(6)         NULL,
    [flag]                         BIT                  NULL,
    [token]                        VARCHAR(36)          NULL,
    [ratio]                        FLOAT                NULL,
    [day]                          DATE                 NULL,
    [clock]                        TIME(6)              NULL,
    [contents]                     VARBINARY(8000)      NULL
);

-- relation: parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名
-- NOTE: Fabric Warehouse does not enforce PRIMARY KEY constraints;
-- [id], [quoted"]]`] is the logical primary key.
CREATE TABLE [parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] (
    [id]                           BIGINT               NOT NULL,
    [quoted"]]`]                   VARCHAR(32)          NOT NULL
);

-- foreign keys
ALTER TABLE [childquoted"]]`] ADD CONSTRAINT [FK_childquoted"]]`_parent_id_quoted"]]`] FOREIGN KEY ([parent_id], [quoted"]]`]) REFERENCES [parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] ([id], [quoted"]]`]) NOT ENFORCED;
ALTER TABLE [childquoted"]]`] ADD CONSTRAINT [FK_childquoted"]]`_parent_id] FOREIGN KEY ([parent_id]) REFERENCES [childquoted"]]`] ([id]) NOT ENFORCED;
