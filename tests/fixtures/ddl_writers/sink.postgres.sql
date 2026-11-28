-- NOTE: identity is only used by the tsql dialect and was ignored (id)

-- ============================================================
-- Table: childquoted"]`
-- ============================================================

DROP TABLE IF EXISTS "app'.""`]"."childquoted""]`" CASCADE;

CREATE TABLE "app'.""`]"."childquoted""]`" (
    "id"                           NUMERIC(20,0) DEFAULT 0 NOT NULL,
    "quoted""]`"                   VARCHAR(32) DEFAULT E'O''Reilly\\path
GO
last' NOT NULL,
    "parent_id"                    SMALLINT             NULL,
    "amount"                       NUMERIC(9,0) DEFAULT 1 NOT NULL,
    "instant"                      TIMESTAMPTZ(6)       NULL,
    "clock"                        TIME(3)              NULL,
    "ratio"                        REAL                 NULL,
    "flag"                         BOOLEAN              NULL,
    "contents"                     BYTEA                NULL,
    CONSTRAINT "PK_childquoted""]`" PRIMARY KEY ("id", "quoted""]`"),
    CONSTRAINT "uq_childquoted""]`_0" UNIQUE ("quoted""]`", "parent_id"),
    CONSTRAINT "uq_childquoted""]`_1" UNIQUE ("flag"),
    CONSTRAINT "ck_amount" CHECK ("amount" >= 0)
);
ALTER TABLE "app'.""`]"."childquoted""]`" ADD CONSTRAINT "ref_parent" FOREIGN KEY ("parent_id", "quoted""]`") REFERENCES "app'.""`]"."gen_parent" ("id", "quoted""]`");

INSERT INTO "app'.""`]"."childquoted""]`" ("id", "quoted""]`", "parent_id", "amount", "instant", "clock", "ratio", "flag", "contents")
VALUES
  (7, 'one', 3, NULL, '1970-01-01 00:00:00+00:00', '00:00:00', 1.5, TRUE, E'\\xaa01');

