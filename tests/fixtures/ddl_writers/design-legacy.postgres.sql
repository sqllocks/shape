-- Schema design 'frozen fixture' (3nf)

-- relation child: childquoted"]`
DROP TABLE IF EXISTS "app'.""`]"."childquoted""]`" CASCADE;

CREATE TABLE "app'.""`]"."childquoted""]`" (
    "id"                           BIGINT               NOT NULL,
    "quoted""]`"                   VARCHAR(32)          NOT NULL,
    "parent_id"                    BIGINT               NOT NULL,
    "description"                  VARCHAR(255)         NULL,
    "wide"                         VARCHAR(8001)        NULL,
    "amount"                       NUMERIC(18,2)        NULL,
    "count"                        NUMERIC(9,0)         NULL,
    "instant"                      TIMESTAMP            NULL,
    "flag"                         BOOLEAN              NULL,
    "token"                        UUID                 NULL,
    "ratio"                        DOUBLE PRECISION     NULL,
    "day"                          DATE                 NULL,
    "clock"                        TIME                 NULL,
    "contents"                     BYTEA                NULL,
    CONSTRAINT "PK_childquoted""]`" PRIMARY KEY ("id", "quoted""]`")
);

-- relation: parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名
DROP TABLE IF EXISTS "app'.""`]"."parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名" CASCADE;

CREATE TABLE "app'.""`]"."parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名" (
    "id"                           BIGINT               NOT NULL,
    "quoted""]`"                   VARCHAR(32)          NOT NULL,
    CONSTRAINT "PK_parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名" PRIMARY KEY ("id", "quoted""]`")
);

-- foreign keys
ALTER TABLE "app'.""`]"."childquoted""]`" ADD CONSTRAINT "FK_childquoted""]`_parent_id_quoted""]`" FOREIGN KEY ("parent_id", "quoted""]`") REFERENCES "app'.""`]"."parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名" ("id", "quoted""]`");
ALTER TABLE "app'.""`]"."childquoted""]`" ADD CONSTRAINT "FK_childquoted""]`_parent_id" FOREIGN KEY ("parent_id") REFERENCES "app'.""`]"."childquoted""]`" ("id");
