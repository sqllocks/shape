-- Schema design 'frozen fixture' (3nf)

-- relation child: childquoted"]`
DROP TABLE IF EXISTS `app'."``]`.`childquoted"]```;

CREATE TABLE `app'."``]`.`childquoted"]``` (
    `id`                           BIGINT               NOT NULL,
    `quoted"]```                   VARCHAR(32)          NOT NULL,
    `parent_id`                    BIGINT               NOT NULL,
    `description`                  VARCHAR(255)         NULL,
    `wide`                         VARCHAR(8001)        NULL,
    `amount`                       DECIMAL(18,2)        NULL,
    `count`                        DECIMAL(9,0)         NULL,
    `instant`                      DATETIME(6)          NULL,
    `flag`                         TINYINT(1)           NULL,
    `token`                        CHAR(36)             NULL,
    `ratio`                        DOUBLE               NULL,
    `day`                          DATE                 NULL,
    `clock`                        TIME(6)              NULL,
    `contents`                     LONGBLOB             NULL,
    PRIMARY KEY (`id`, `quoted"]```)
);

-- relation: parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名
DROP TABLE IF EXISTS `app'."``]`.`parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名`;

CREATE TABLE `app'."``]`.`parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名` (
    `id`                           BIGINT               NOT NULL,
    `quoted"]```                   VARCHAR(32)          NOT NULL,
    PRIMARY KEY (`id`, `quoted"]```)
);

-- foreign keys
ALTER TABLE `app'."``]`.`childquoted"]``` ADD CONSTRAINT `FK_childquoted"]``_parent_id_quoted"]``` FOREIGN KEY (`parent_id`, `quoted"]```) REFERENCES `app'."``]`.`parent名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名名` (`id`, `quoted"]```);
ALTER TABLE `app'."``]`.`childquoted"]``` ADD CONSTRAINT `FK_childquoted"]``_parent_id` FOREIGN KEY (`parent_id`) REFERENCES `app'."``]`.`childquoted"]``` (`id`);
