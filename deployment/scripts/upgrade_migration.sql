-- ============================================================
-- NSE News Automation — UPGRADE MIGRATION
-- Safe to run on existing database: all statements use
-- IF NOT EXISTS / ADD COLUMN IF NOT EXISTS patterns.
-- Run: mysql -u root -p your_db < upgrade_migration.sql
-- ============================================================

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

-- ──────────────────────────────────────────────────────────
-- 1. Extend scraped_pdfs with new columns
-- ──────────────────────────────────────────────────────────

ALTER TABLE `scraped_pdfs`
  MODIFY COLUMN `status` ENUM(
    'pending','downloading','downloaded','failed','processed','skipped','duplicate'
  ) NOT NULL DEFAULT 'pending';

-- Add content_hash column (idempotent)
SET @col_exists = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'scraped_pdfs'
    AND COLUMN_NAME = 'content_hash'
);
SET @sql = IF(@col_exists = 0,
  'ALTER TABLE `scraped_pdfs` ADD COLUMN `content_hash` VARCHAR(64) DEFAULT NULL AFTER `url_hash`',
  'SELECT "content_hash already exists"'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'scraped_pdfs' AND COLUMN_NAME = 'extract_attempts'
);
SET @sql = IF(@col_exists = 0,
  'ALTER TABLE `scraped_pdfs` ADD COLUMN `extract_attempts` INT NOT NULL DEFAULT 0 AFTER `download_attempts`',
  'SELECT "extract_attempts already exists"'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'scraped_pdfs' AND COLUMN_NAME = 'ai_attempts'
);
SET @sql = IF(@col_exists = 0,
  'ALTER TABLE `scraped_pdfs` ADD COLUMN `ai_attempts` INT NOT NULL DEFAULT 0 AFTER `extract_attempts`',
  'SELECT "ai_attempts already exists"'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'scraped_pdfs' AND COLUMN_NAME = 'next_retry_at'
);
SET @sql = IF(@col_exists = 0,
  'ALTER TABLE `scraped_pdfs` ADD COLUMN `next_retry_at` DATETIME DEFAULT NULL',
  'SELECT "next_retry_at already exists"'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- Indexes for new columns
CREATE INDEX IF NOT EXISTS `ix_scraped_pdfs_content_hash` ON `scraped_pdfs` (`content_hash`);
CREATE INDEX IF NOT EXISTS `ix_scraped_pdfs_next_retry`   ON `scraped_pdfs` (`next_retry_at`);

-- ──────────────────────────────────────────────────────────
-- 2. Extend auto_generated_news with hash columns
-- ──────────────────────────────────────────────────────────

SET @col_exists = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'auto_generated_news' AND COLUMN_NAME = 'title_hash'
);
SET @sql = IF(@col_exists = 0,
  'ALTER TABLE `auto_generated_news` ADD COLUMN `title_hash` VARCHAR(64) DEFAULT NULL',
  'SELECT "title_hash already exists"'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'auto_generated_news' AND COLUMN_NAME = 'body_hash'
);
SET @sql = IF(@col_exists = 0,
  'ALTER TABLE `auto_generated_news` ADD COLUMN `body_hash` VARCHAR(64) DEFAULT NULL',
  'SELECT "body_hash already exists"'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

CREATE INDEX IF NOT EXISTS `ix_auto_news_title_hash` ON `auto_generated_news` (`title_hash`);

-- ──────────────────────────────────────────────────────────
-- 3. Extend scraper_settings with new columns
-- ──────────────────────────────────────────────────────────

ALTER TABLE `scraper_settings`
  MODIFY COLUMN `id` INT NOT NULL AUTO_INCREMENT;

SET @col_exists = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'scraper_settings' AND COLUMN_NAME = 'is_encrypted'
);
SET @sql = IF(@col_exists = 0,
  'ALTER TABLE `scraper_settings` ADD COLUMN `is_encrypted` TINYINT(1) NOT NULL DEFAULT 0',
  'SELECT "is_encrypted already exists"'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'scraper_settings' AND COLUMN_NAME = 'updated_by'
);
SET @sql = IF(@col_exists = 0,
  'ALTER TABLE `scraper_settings` ADD COLUMN `updated_by` INT DEFAULT NULL',
  'SELECT "updated_by already exists"'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- Add new default settings
INSERT IGNORE INTO `scraper_settings` (`key`, `value`, `description`) VALUES
  ('ai_generation_enabled',    'true',  'Enable AI article generation'),
  ('max_download_attempts',    '3',     'Max PDF download retry attempts'),
  ('max_extract_attempts',     '2',     'Max text extraction retry attempts'),
  ('max_ai_attempts',          '3',     'Max AI generation retry attempts'),
  ('duplicate_check_title',    'true',  'Check article title similarity'),
  ('ocr_enabled',              'true',  'Enable OCR fallback'),
  ('auto_publish',             'false', 'Auto-publish generated articles'),
  ('default_news_status',      'draft', 'Default status for new articles'),
  ('default_category_id',      '1',     'Default PHP category FK'),
  ('news_author_id',           '1',     'Default PHP author FK');

-- ──────────────────────────────────────────────────────────
-- 4. Extend scraper_logs with new stage values
-- ──────────────────────────────────────────────────────────

ALTER TABLE `scraper_logs`
  MODIFY COLUMN `stage` ENUM(
    'scraper','downloader','extractor','ocr','ai','scheduler',
    'api','system','duplicate','retry'
  ) NOT NULL;

-- ──────────────────────────────────────────────────────────
-- 5. NEW: retry_queue
-- ──────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS `retry_queue` (
  `id`              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `pdf_id`          BIGINT UNSIGNED NOT NULL,
  `stage`           ENUM('download','extract','ai_generate','db_insert') NOT NULL,
  `attempt_number`  INT NOT NULL DEFAULT 1,
  `max_attempts`    INT NOT NULL DEFAULT 5,
  `error_type`      VARCHAR(100) DEFAULT NULL,
  `error_message`   TEXT DEFAULT NULL,
  `next_retry_at`   DATETIME NOT NULL,
  `status`          ENUM('pending','processing','succeeded','exhausted') NOT NULL DEFAULT 'pending',
  `created_at`      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `resolved_at`     DATETIME DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `ix_retry_status_next` (`status`, `next_retry_at`),
  KEY `ix_retry_pdf_stage`   (`pdf_id`, `stage`),
  CONSTRAINT `fk_rq_pdf`
    FOREIGN KEY (`pdf_id`) REFERENCES `scraped_pdfs` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ──────────────────────────────────────────────────────────
-- 6. NEW: duplicate_logs
-- ──────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS `duplicate_logs` (
  `id`               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `pdf_url`          VARCHAR(2048) NOT NULL,
  `url_hash`         VARCHAR(64)   NOT NULL,
  `duplicate_type`   ENUM('url_hash','content_hash','title_similarity','slug_conflict','php_news_title') NOT NULL,
  `existing_pdf_id`  BIGINT UNSIGNED DEFAULT NULL,
  `symbol`           VARCHAR(50)   DEFAULT NULL,
  `created_at`       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `ix_dup_url_hash`  (`url_hash`),
  KEY `ix_dup_created`   (`created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ──────────────────────────────────────────────────────────
-- 7. NEW: worker_state
-- ──────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS `worker_state` (
  `id`                  INT NOT NULL AUTO_INCREMENT,
  `worker_id`           VARCHAR(50) NOT NULL,
  `status`              ENUM('idle','running','paused','stopped','error') NOT NULL DEFAULT 'idle',
  `current_stage`       VARCHAR(50)  DEFAULT NULL,
  `current_pdf_id`      BIGINT UNSIGNED DEFAULT NULL,
  `current_pdf_symbol`  VARCHAR(50)  DEFAULT NULL,
  `last_heartbeat`      DATETIME DEFAULT NULL,
  `started_at`          DATETIME DEFAULT NULL,
  `pipeline_run_count`  INT NOT NULL DEFAULT 0,
  `last_run_summary`    TEXT DEFAULT NULL,
  `updated_at`          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_worker_id` (`worker_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT IGNORE INTO `worker_state` (`worker_id`, `status`) VALUES ('main_pipeline', 'idle');

-- ──────────────────────────────────────────────────────────
-- 8. NEW: admin_sessions
-- ──────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS `admin_sessions` (
  `id`             INT NOT NULL AUTO_INCREMENT,
  `user_id`        INT NOT NULL,
  `session_token`  VARCHAR(128) NOT NULL,
  `ip_address`     VARCHAR(45)  DEFAULT NULL,
  `user_agent`     VARCHAR(512) DEFAULT NULL,
  `expires_at`     DATETIME NOT NULL,
  `created_at`     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `last_activity`  DATETIME DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_session_token` (`session_token`),
  KEY `ix_sessions_expires` (`expires_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ──────────────────────────────────────────────────────────
-- 9. NEW: processing_stats
-- ──────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS `processing_stats` (
  `id`                  INT NOT NULL AUTO_INCREMENT,
  `stat_date`           DATETIME NOT NULL,
  `pdfs_scraped`        INT NOT NULL DEFAULT 0,
  `pdfs_downloaded`     INT NOT NULL DEFAULT 0,
  `pdfs_extracted`      INT NOT NULL DEFAULT 0,
  `articles_generated`  INT NOT NULL DEFAULT 0,
  `duplicates_skipped`  INT NOT NULL DEFAULT 0,
  `failures`            INT NOT NULL DEFAULT 0,
  `retries`             INT NOT NULL DEFAULT 0,
  `ocr_used_count`      INT NOT NULL DEFAULT 0,
  `avg_generation_ms`   FLOAT DEFAULT NULL,
  `total_tokens_used`   INT NOT NULL DEFAULT 0,
  `updated_at`          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_stat_date` (`stat_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

SET FOREIGN_KEY_CHECKS = 1;

SELECT 'Migration complete' AS result;
