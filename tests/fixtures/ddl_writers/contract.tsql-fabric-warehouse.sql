-- Contract emitted by Shape (shape-contract-emit, version 1), dialect tsql-fabric-warehouse

-- table: orderquoted"]`
CREATE TABLE [orderquoted"]]`] (
    [id]                           BIGINT               NOT NULL,
    [ratio]                        FLOAT                NULL,
    [inferred]                     BIGINT               NULL,
    [flag]                         BIT                  NULL,
    [day]                          DATE                 NULL,
    [instant]                      DATETIME2(6)         NULL,
    [quoted"]]`]                   VARCHAR(MAX)         NULL,
    [email]                        VARCHAR(MAX)         NULL,
    [名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] VARCHAR(MAX)         NULL,
    [last]                         VARCHAR(MAX)         NULL,
    CONSTRAINT [UQ_orderquoted"]]`_id] UNIQUE NONCLUSTERED ([id]) NOT ENFORCED,
    CONSTRAINT [UQ_orderquoted"]]`_名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] UNIQUE NONCLUSTERED ([名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名]) NOT ENFORCED
);
GO

-- table: order
CREATE TABLE [order] (
    [line_id]                      VARCHAR(MAX)         NULL,
    CONSTRAINT [UQ_order_line_id] UNIQUE NONCLUSTERED ([line_id]) NOT ENFORCED
);
GO

-- table: order_line
CREATE TABLE [order_line] (
    [id]                           VARCHAR(MAX)         NULL,
    CONSTRAINT [UQ_order_line_id_f0bce451] UNIQUE NONCLUSTERED ([id]) NOT ENFORCED
);
GO
