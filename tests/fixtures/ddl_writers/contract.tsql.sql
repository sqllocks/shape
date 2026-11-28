-- Contract emitted by Shape (shape-contract-emit, version 1), dialect tsql

-- table: orderquoted"]`
CREATE TABLE [orderquoted"]]`] (
    [id]                           BIGINT               NOT NULL,
    [ratio]                        FLOAT                NULL,
    [inferred]                     BIGINT               NULL,
    [flag]                         BIT                  NULL,
    [day]                          DATE                 NULL,
    [instant]                      DATETIME2            NULL,
    [quoted"]]`]                   NVARCHAR(255)        NULL,
    [email]                        NVARCHAR(MAX)        NULL,
    [名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] NVARCHAR(260)        NULL,
    [last]                         NVARCHAR(MAX)        NULL,
    CONSTRAINT [UQ_orderquoted"]]`_id] UNIQUE ([id]),
    CONSTRAINT [CK_orderquoted"]]`_id_range] CHECK ([id] >= 1),
    CONSTRAINT [CK_orderquoted"]]`_ratio_range] CHECK ([ratio] BETWEEN -3.5 AND 10),
    CONSTRAINT [CK_orderquoted"]]`_inferred_range] CHECK ([inferred] <= 9),
    CONSTRAINT [CK_orderquoted"]]`_flag_values] CHECK ([flag] IN (1, 0)),
    CONSTRAINT [CK_orderquoted"]]`_quoted"]]`_values] CHECK ([quoted"]]`] IN (N'O''Reilly\path', N'first' + NCHAR(10) + N'GO' + NCHAR(10) + N'last')),
    CONSTRAINT [UQ_orderquoted"]]`_名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] UNIQUE ([名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名]),
    CONSTRAINT [CK_orderquoted"]]`_名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名_values] CHECK ([名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名] IN (N'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'))
);
GO

-- table: order
CREATE TABLE [order] (
    [line_id]                      NVARCHAR(MAX)        NULL,
    CONSTRAINT [UQ_order_line_id] UNIQUE ([line_id])
);
GO

-- table: order_line
CREATE TABLE [order_line] (
    [id]                           NVARCHAR(MAX)        NULL,
    CONSTRAINT [UQ_order_line_id_f0bce451] UNIQUE ([id])
);
GO
