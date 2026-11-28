-- Contract emitted by Shape (shape-contract-emit, version 1), dialect postgres

-- table: orderquoted"]`
CREATE TABLE "orderquoted""]`" (
    "id"                           BIGINT               NOT NULL,
    "ratio"                        DOUBLE PRECISION     NULL,
    "inferred"                     BIGINT               NULL,
    "flag"                         BOOLEAN              NULL,
    "day"                          DATE                 NULL,
    "instant"                      TIMESTAMP            NULL,
    "quoted""]`"                   VARCHAR(255)         NULL,
    "email"                        TEXT                 NULL,
    "名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名" VARCHAR(260)         NULL,
    "last"                         TEXT                 NULL,
    CONSTRAINT "UQ_orderquoted""]`_id" UNIQUE ("id"),
    CONSTRAINT "CK_orderquoted""]`_id_range" CHECK ("id" >= 1),
    CONSTRAINT "CK_orderquoted""]`_ratio_range" CHECK ("ratio" BETWEEN -3.5 AND 10),
    CONSTRAINT "CK_orderquoted""]`_inferred_range" CHECK ("inferred" <= 9),
    CONSTRAINT "CK_orderquoted""]`_flag_values" CHECK ("flag" IN (TRUE, FALSE)),
    CONSTRAINT "CK_orderquoted""]`_quoted""]`_values" CHECK ("quoted""]`" IN (E'O''Reilly\\path', 'first
GO
last')),
    CONSTRAINT "CK_orderquoted""]`_email_pattern" CHECK ("email" ~ E'^[a-zA-Z0-9._%+\\-]+@[a-zA-Z0-9.\\-]+\\.[a-zA-Z]{2,}$'),
    CONSTRAINT "CK_orderquoted""]`_email_regex" CHECK ("email" ~ E'^(?:\\w+@\\w+\\.com)$'),
    CONSTRAINT "UQ_orderquoted""]`_名名名名名名名名名名名名_6691cfbc" UNIQUE ("名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名"),
    CONSTRAINT "CK_orderquoted""]`_名名名名名名名名名名名名_59950809" CHECK ("名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名" IN ('xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'))
);

-- table: order
CREATE TABLE "order" (
    "line_id"                      TEXT                 NULL,
    CONSTRAINT "UQ_order_line_id" UNIQUE ("line_id")
);

-- table: order_line
CREATE TABLE "order_line" (
    "id"                           TEXT                 NULL,
    CONSTRAINT "UQ_order_line_id_f0bce451" UNIQUE ("id")
);
