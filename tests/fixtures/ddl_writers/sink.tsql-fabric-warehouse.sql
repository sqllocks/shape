-- NOTE: identity is not supported by Fabric Warehouse and was ignored (id)

-- ============================================================
-- Table: childquoted"]`
-- ============================================================

-- NOTE: tsql-fabric-warehouse cannot hold CHECK constraints; they are not written
-- NOTE: tsql-fabric-warehouse cannot hold DEFAULT constraints; they are not written
DROP TABLE IF EXISTS [app'."`]]].[childquoted"]]`];
GO
-- NOTE: Fabric Warehouse does not enforce PRIMARY KEY constraints;
-- [id], [quoted"]]`] is the logical primary key.
CREATE TABLE [app'."`]]].[childquoted"]]`] (
    [id]                           DECIMAL(20,0)        NOT NULL,
    [quoted"]]`]                   VARCHAR(32)          NOT NULL,
    [parent_id]                    SMALLINT             NULL,
    [amount]                       DECIMAL(9,0)         NOT NULL,
    [instant]                      DATETIME2(6)         NULL,
    [clock]                        TIME(3)              NULL,
    [ratio]                        REAL                 NULL,
    [flag]                         BIT                  NULL,
    [contents]                     VARBINARY(8000)      NULL
);
GO
ALTER TABLE [app'."`]]].[childquoted"]]`] ADD CONSTRAINT [uq_childquoted"]]`_0] UNIQUE NONCLUSTERED ([quoted"]]`], [parent_id]) NOT ENFORCED;
GO
ALTER TABLE [app'."`]]].[childquoted"]]`] ADD CONSTRAINT [uq_childquoted"]]`_1] UNIQUE NONCLUSTERED ([flag]) NOT ENFORCED;
GO
ALTER TABLE [app'."`]]].[childquoted"]]`] ADD CONSTRAINT [ref_parent] FOREIGN KEY ([parent_id], [quoted"]]`]) REFERENCES [app'."`]]].[gen_parent] ([id], [quoted"]]`]) NOT ENFORCED;
GO

INSERT INTO [app'."`]]].[childquoted"]]`] ([id], [quoted"]]`], [parent_id], [amount], [instant], [clock], [ratio], [flag], [contents])
VALUES
  (7, 'one', 3, NULL, '1970-01-01 00:00:00', '00:00:00', 1.5, 1, 0xaa01);
GO

