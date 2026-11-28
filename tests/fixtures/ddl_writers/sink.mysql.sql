-- NOTE: identity is only used by the tsql dialect and was ignored (id)

-- ============================================================
-- Table: childquoted"]`
-- ============================================================

SET time_zone = '+00:00';

DROP TABLE IF EXISTS `app'."``]`.`childquoted"]```;

CREATE TABLE `app'."``]`.`childquoted"]``` (
    `id`                           DECIMAL(20,0) DEFAULT 0 NOT NULL,
    `quoted"]```                   VARCHAR(32) DEFAULT _utf8mb4 X'4f275265696c6c795c706174680a474f0a6c617374' NOT NULL,
    `parent_id`                    SMALLINT             NULL,
    `amount`                       DECIMAL(9,0) DEFAULT 1 NOT NULL,
    `instant`                      TIMESTAMP(6)         NULL,
    `clock`                        TIME(3)              NULL,
    `ratio`                        FLOAT                NULL,
    `flag`                         TINYINT(1)           NULL,
    `contents`                     LONGBLOB             NULL,
    PRIMARY KEY (`id`, `quoted"]```),
    CONSTRAINT `uq_childquoted"]``_0` UNIQUE (`quoted"]```, `parent_id`),
    CONSTRAINT `uq_childquoted"]``_1` UNIQUE (`flag`),
    CONSTRAINT `ck_amount` CHECK (`amount` >= 0)
);
ALTER TABLE `app'."``]`.`childquoted"]``` ADD CONSTRAINT `ref_parent` FOREIGN KEY (`parent_id`, `quoted"]```) REFERENCES `app'."``]`.`gen_parent` (`id`, `quoted"]```);

INSERT INTO `app'."``]`.`childquoted"]``` (`id`, `quoted"]```, `parent_id`, `amount`, `instant`, `clock`, `ratio`, `flag`, `contents`)
VALUES
  (7, 'one', 3, NULL, '1970-01-01 00:00:00', '00:00:00', 1.5, 1, X'aa01');

