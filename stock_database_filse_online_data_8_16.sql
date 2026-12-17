-- --------------------------------------------------------
-- Host:                         135.125.65.213
-- Server version:               10.5.29-MariaDB - mariadb.org binary distribution
-- Server OS:                    Win64
-- HeidiSQL Version:             12.14.0.7165
-- --------------------------------------------------------

/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET NAMES utf8 */;
/*!50503 SET NAMES utf8mb4 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*!40111 SET @OLD_SQL_NOTES=@@SQL_NOTES, SQL_NOTES=0 */;


-- Dumping database structure for llqzqipe_finance
CREATE DATABASE IF NOT EXISTS `llqzqipe_finance` /*!40100 DEFAULT CHARACTER SET utf8 COLLATE utf8_general_ci */;
USE `llqzqipe_finance`;

-- Dumping structure for table llqzqipe_finance.activity_logs
CREATE TABLE IF NOT EXISTS `activity_logs` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(10) unsigned DEFAULT NULL,
  `action` varchar(50) NOT NULL,
  `entity_type` varchar(50) DEFAULT NULL,
  `entity_id` int(11) DEFAULT NULL,
  `description` text DEFAULT NULL,
  `ip_address` varchar(45) DEFAULT NULL,
  `user_agent` text DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  KEY `idx_user` (`user_id`),
  KEY `idx_action` (`action`),
  KEY `idx_entity` (`entity_type`,`entity_id`),
  KEY `idx_created` (`created_at`),
  CONSTRAINT `activity_logs_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=441 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.ad_impressions
CREATE TABLE IF NOT EXISTS `ad_impressions` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `ad_id` int(11) NOT NULL,
  `ip_address` varchar(45) DEFAULT NULL,
  `user_agent` text DEFAULT NULL,
  `referrer` varchar(500) DEFAULT NULL,
  `page_url` varchar(500) DEFAULT NULL,
  `country` varchar(100) DEFAULT NULL,
  `city` varchar(100) DEFAULT NULL,
  `region` varchar(100) DEFAULT NULL,
  `device_type` varchar(30) DEFAULT NULL,
  `browser` varchar(80) DEFAULT NULL,
  `os` varchar(80) DEFAULT NULL,
  `event_type` enum('impression','click') DEFAULT 'impression',
  `view_duration` int(11) DEFAULT 0 COMMENT 'seconds user spent viewing this ad',
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  KEY `idx_ad_id` (`ad_id`),
  KEY `idx_created_at` (`created_at`),
  KEY `idx_country` (`country`),
  KEY `idx_created_event` (`created_at`,`event_type`),
  KEY `idx_ad_event_created` (`ad_id`,`event_type`,`created_at`),
  KEY `idx_created_city` (`created_at`,`city`),
  KEY `idx_created_browser` (`created_at`,`browser`),
  KEY `idx_created_ref` (`created_at`,`referrer`(100))
) ENGINE=InnoDB AUTO_INCREMENT=5753 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.admin_sessions
CREATE TABLE IF NOT EXISTS `admin_sessions` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `session_token` varchar(128) NOT NULL,
  `ip_address` varchar(45) DEFAULT NULL,
  `user_agent` varchar(512) DEFAULT NULL,
  `expires_at` datetime NOT NULL,
  `created_at` datetime NOT NULL,
  `last_activity` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `session_token` (`session_token`),
  KEY `ix_admin_sessions_token` (`session_token`),
  KEY `ix_admin_sessions_expires` (`expires_at`)
) ENGINE=InnoDB AUTO_INCREMENT=33 DEFAULT CHARSET=utf8 COLLATE=utf8_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.advertisements
CREATE TABLE IF NOT EXISTS `advertisements` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(150) NOT NULL,
  `company` varchar(150) DEFAULT NULL,
  `spend_amount` decimal(12,2) DEFAULT 0.00,
  `description` text DEFAULT NULL,
  `position` varchar(50) NOT NULL COMMENT 'header, sidebar, footer, inline',
  `ad_code` text NOT NULL,
  `link_url` varchar(500) DEFAULT NULL,
  `image_url` varchar(500) DEFAULT NULL,
  `start_date` date DEFAULT NULL,
  `end_date` date DEFAULT NULL,
  `impressions` int(11) DEFAULT 0,
  `impression_limit` int(11) DEFAULT 0,
  `clicks` int(11) DEFAULT 0,
  `shares` int(11) DEFAULT 0,
  `spend` decimal(12,2) DEFAULT 0.00,
  `status` enum('active','inactive','expired') DEFAULT 'active',
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  `target_type` varchar(20) DEFAULT 'all',
  `target_country` varchar(100) DEFAULT NULL,
  `target_state` varchar(100) DEFAULT NULL,
  `target_city` varchar(255) DEFAULT NULL,
  `target_area` varchar(255) DEFAULT NULL,
  `target_country_code` varchar(5) DEFAULT NULL,
  `target_state_code` varchar(10) DEFAULT NULL,
  `target_lat` decimal(10,7) DEFAULT NULL,
  `target_lng` decimal(10,7) DEFAULT NULL,
  `target_radius_km` decimal(8,2) DEFAULT NULL,
  `created_by` varchar(150) DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_position` (`position`),
  KEY `idx_status` (`status`),
  KEY `idx_company` (`company`)
) ENGINE=InnoDB AUTO_INCREMENT=15 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.ai_rewrites
CREATE TABLE IF NOT EXISTS `ai_rewrites` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(10) unsigned DEFAULT NULL,
  `original_text` longtext NOT NULL,
  `rewritten_text` longtext NOT NULL,
  `style` varchar(50) DEFAULT NULL,
  `word_count_original` int(11) DEFAULT NULL,
  `word_count_rewritten` int(11) DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  KEY `idx_user` (`user_id`),
  CONSTRAINT `ai_rewrites_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=52 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.auto_generated_news
CREATE TABLE IF NOT EXISTS `auto_generated_news` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `pdf_id` bigint(20) DEFAULT NULL,
  `article_title` varchar(512) NOT NULL,
  `article_slug` varchar(512) NOT NULL,
  `article_summary` text DEFAULT NULL,
  `article_body` longtext NOT NULL,
  `seo_title` varchar(512) DEFAULT NULL,
  `seo_description` varchar(512) DEFAULT NULL,
  `seo_keywords` text DEFAULT NULL,
  `suggested_category` varchar(255) DEFAULT NULL,
  `category_id` int(11) DEFAULT NULL COMMENT 'FK to PHP categories',
  `author_id` int(11) DEFAULT NULL COMMENT 'FK to PHP users',
  `company_name` varchar(512) DEFAULT NULL,
  `symbol` varchar(50) DEFAULT NULL,
  `status` varchar(50) NOT NULL DEFAULT 'draft',
  `ai_model_used` varchar(100) DEFAULT NULL,
  `ai_tokens_used` int(11) DEFAULT NULL,
  `generation_time_ms` int(11) DEFAULT NULL,
  `created_at` datetime NOT NULL,
  `updated_at` datetime NOT NULL,
  `published_at` datetime DEFAULT NULL,
  `title_hash` varchar(64) DEFAULT NULL,
  `body_hash` varchar(64) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_auto_news_slug` (`article_slug`),
  KEY `ix_auto_news_created_at` (`created_at`),
  KEY `ix_auto_news_status` (`status`),
  KEY `ix_auto_news_symbol` (`symbol`),
  KEY `auto_generated_news_ibfk_1` (`pdf_id`),
  CONSTRAINT `auto_generated_news_ibfk_1` FOREIGN KEY (`pdf_id`) REFERENCES `scraped_pdfs` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB AUTO_INCREMENT=327 DEFAULT CHARSET=utf8 COLLATE=utf8_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.categories
CREATE TABLE IF NOT EXISTS `categories` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(100) NOT NULL,
  `slug` varchar(100) NOT NULL,
  `icon` varchar(50) DEFAULT '',
  `description` text DEFAULT NULL,
  `sort_order` int(11) NOT NULL DEFAULT 0,
  `parent_id` int(11) DEFAULT 0,
  `status` enum('active','inactive') DEFAULT 'active',
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `slug` (`slug`)
) ENGINE=InnoDB AUTO_INCREMENT=44 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.categories_old
CREATE TABLE IF NOT EXISTS `categories_old` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(100) NOT NULL,
  `slug` varchar(100) NOT NULL,
  `icon` varchar(50) DEFAULT NULL,
  `description` text DEFAULT NULL,
  `parent_id` int(11) DEFAULT NULL,
  `status` enum('active','inactive') DEFAULT 'active',
  `sort_order` int(11) DEFAULT 0,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `slug` (`slug`),
  KEY `parent_id` (`parent_id`),
  KEY `idx_slug` (`slug`),
  KEY `idx_status` (`status`),
  CONSTRAINT `categories_old_ibfk_1` FOREIGN KEY (`parent_id`) REFERENCES `categories_old` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB AUTO_INCREMENT=14 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.comments
CREATE TABLE IF NOT EXISTS `comments` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `news_id` int(10) unsigned NOT NULL,
  `parent_id` int(10) unsigned DEFAULT NULL,
  `user_id` int(10) unsigned DEFAULT NULL COMMENT 'NULL = guest comment',
  `user_name` varchar(80) NOT NULL,
  `comment` text NOT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `status` enum('approved','pending','rejected') DEFAULT 'pending',
  `author_ip` varchar(45) DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `user_id` (`user_id`),
  KEY `idx_news` (`news_id`),
  KEY `idx_parent` (`parent_id`),
  CONSTRAINT `comments_ibfk_2` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_comment_parent` FOREIGN KEY (`parent_id`) REFERENCES `comments` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=185 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.comments_old
CREATE TABLE IF NOT EXISTS `comments_old` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `news_id` int(11) NOT NULL,
  `user_id` int(10) unsigned DEFAULT NULL,
  `parent_id` int(11) DEFAULT NULL,
  `content` text NOT NULL,
  `author_name` varchar(100) DEFAULT NULL,
  `author_email` varchar(100) DEFAULT NULL,
  `author_ip` varchar(45) DEFAULT NULL,
  `status` enum('approved','pending','spam','trash') DEFAULT 'pending',
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  KEY `user_id` (`user_id`),
  KEY `parent_id` (`parent_id`),
  KEY `idx_news` (`news_id`),
  KEY `idx_status` (`status`),
  CONSTRAINT `comments_old_ibfk_1` FOREIGN KEY (`news_id`) REFERENCES `news_old` (`id`) ON DELETE CASCADE,
  CONSTRAINT `comments_old_ibfk_2` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `comments_old_ibfk_3` FOREIGN KEY (`parent_id`) REFERENCES `comments_old` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.duplicate_logs
CREATE TABLE IF NOT EXISTS `duplicate_logs` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `pdf_url` varchar(2048) NOT NULL,
  `url_hash` varchar(64) NOT NULL,
  `duplicate_type` varchar(50) NOT NULL,
  `existing_pdf_id` bigint(20) DEFAULT NULL,
  `symbol` varchar(50) DEFAULT NULL,
  `created_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  KEY `ix_dup_log_url_hash` (`url_hash`),
  KEY `ix_dup_log_created_at` (`created_at`)
) ENGINE=InnoDB AUTO_INCREMENT=82 DEFAULT CHARSET=utf8 COLLATE=utf8_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.live_visitor_locations
CREATE TABLE IF NOT EXISTS `live_visitor_locations` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `session_id` varchar(128) DEFAULT NULL,
  `ip_address` varchar(45) DEFAULT NULL,
  `latitude` decimal(10,8) DEFAULT NULL,
  `longitude` decimal(11,8) DEFAULT NULL,
  `city` varchar(100) DEFAULT NULL,
  `state` varchar(100) DEFAULT NULL,
  `country` varchar(100) DEFAULT NULL,
  `pincode` varchar(20) DEFAULT NULL,
  `device_type` varchar(30) DEFAULT NULL,
  `browser` varchar(80) DEFAULT NULL,
  `last_updated` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `idx_session_ip` (`session_id`,`ip_address`),
  KEY `idx_last_updated` (`last_updated`),
  KEY `idx_city` (`city`)
) ENGINE=InnoDB AUTO_INCREMENT=3692 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.market_indices
CREATE TABLE IF NOT EXISTS `market_indices` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(50) NOT NULL,
  `symbol` varchar(20) NOT NULL,
  `current_value` decimal(12,2) DEFAULT NULL,
  `change_value` decimal(10,2) DEFAULT NULL,
  `change_percent` decimal(6,2) DEFAULT NULL,
  `open_value` decimal(12,2) DEFAULT NULL,
  `high_value` decimal(12,2) DEFAULT NULL,
  `low_value` decimal(12,2) DEFAULT NULL,
  `close_value` decimal(12,2) DEFAULT NULL,
  `last_updated` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `symbol` (`symbol`),
  KEY `idx_symbol` (`symbol`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.media
CREATE TABLE IF NOT EXISTS `media` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(10) unsigned DEFAULT NULL,
  `filename` varchar(255) NOT NULL,
  `original_filename` varchar(255) NOT NULL,
  `file_path` varchar(500) NOT NULL,
  `file_type` varchar(50) DEFAULT NULL,
  `file_size` int(11) DEFAULT NULL,
  `mime_type` varchar(100) DEFAULT NULL,
  `width` int(11) DEFAULT NULL,
  `height` int(11) DEFAULT NULL,
  `alt_text` varchar(255) DEFAULT NULL,
  `caption` text DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  KEY `idx_user` (`user_id`),
  KEY `idx_type` (`file_type`),
  CONSTRAINT `media_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=607 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.nav_items
CREATE TABLE IF NOT EXISTS `nav_items` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `label` varchar(100) NOT NULL,
  `url` varchar(255) DEFAULT '#',
  `icon` varchar(50) DEFAULT '',
  `type` enum('link','dropdown','auto_stocks','auto_sectors','auto_categories') DEFAULT 'link',
  `parent_id` int(11) DEFAULT NULL,
  `sort_order` int(11) DEFAULT 0,
  `open_new_tab` tinyint(1) DEFAULT 0,
  `status` enum('active','inactive') DEFAULT 'active',
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  KEY `idx_parent` (`parent_id`),
  KEY `idx_sort` (`sort_order`),
  KEY `idx_status` (`status`)
) ENGINE=InnoDB AUTO_INCREMENT=16 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.news
CREATE TABLE IF NOT EXISTS `news` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `category_id` int(11) DEFAULT NULL,
  `author_id` int(11) DEFAULT NULL,
  `title` varchar(255) NOT NULL,
  `slug` varchar(255) NOT NULL,
  `excerpt` text DEFAULT NULL,
  `content` longtext DEFAULT NULL,
  `thumbnail` varchar(255) DEFAULT NULL,
  `subcategory` varchar(50) DEFAULT NULL,
  `rating` enum('A','B','C','D') DEFAULT NULL,
  `stock_id` int(11) DEFAULT NULL,
  `stock_symbol` varchar(20) DEFAULT NULL,
  `status` enum('published','draft','archived') DEFAULT 'published',
  `is_featured` tinyint(1) DEFAULT 0,
  `is_breaking` tinyint(1) DEFAULT 0,
  `is_boosted` tinyint(1) DEFAULT 0,
  `is_top` tinyint(1) DEFAULT 0,
  `views` int(11) DEFAULT 0,
  `shares` int(11) NOT NULL DEFAULT 0,
  `likes` int(11) NOT NULL DEFAULT 0,
  `saves` int(11) NOT NULL DEFAULT 0,
  `comments_count` int(11) DEFAULT 0,
  `published_at` timestamp NULL DEFAULT current_timestamp(),
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  `sector_id` int(11) DEFAULT NULL,
  `sub_category_id` int(11) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `slug` (`slug`),
  KEY `category_id` (`category_id`),
  KEY `author_id` (`author_id`),
  KEY `sector_id` (`sector_id`),
  KEY `idx_news_id` (`id`)
) ENGINE=InnoDB AUTO_INCREMENT=354 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.news_backup
CREATE TABLE IF NOT EXISTS `news_backup` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `title` varchar(350) NOT NULL,
  `slug` varchar(380) NOT NULL,
  `description` text NOT NULL COMMENT 'Article body/content',
  `excerpt` varchar(500) DEFAULT NULL COMMENT 'Short summary for cards',
  `thumbnail` varchar(400) DEFAULT NULL,
  `category` enum('india','global') NOT NULL DEFAULT 'india',
  `subcategory` enum('market','economy','ipo','commodity','currency','war','pandemic','general') NOT NULL DEFAULT 'general',
  `related_stock_id` int(10) unsigned DEFAULT NULL,
  `views` int(10) unsigned NOT NULL DEFAULT 0,
  `status` enum('published','draft') NOT NULL DEFAULT 'published',
  `published_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `slug` (`slug`),
  KEY `related_stock_id` (`related_stock_id`),
  KEY `idx_category` (`category`),
  KEY `idx_subcategory` (`subcategory`),
  KEY `idx_published` (`published_at`),
  KEY `idx_status` (`status`),
  FULLTEXT KEY `idx_search` (`title`,`excerpt`,`description`)
) ENGINE=InnoDB AUTO_INCREMENT=9 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.news_likes
CREATE TABLE IF NOT EXISTS `news_likes` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `user_id` int(10) unsigned NOT NULL,
  `news_id` int(11) NOT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_user_news_like` (`user_id`,`news_id`),
  KEY `news_id` (`news_id`),
  CONSTRAINT `news_likes_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=134 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.news_old
CREATE TABLE IF NOT EXISTS `news_old` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `title` varchar(255) NOT NULL,
  `slug` varchar(255) NOT NULL,
  `content` longtext NOT NULL,
  `excerpt` text DEFAULT NULL,
  `original_content` longtext DEFAULT NULL,
  `featured_image` varchar(255) DEFAULT NULL,
  `category_id` int(11) DEFAULT NULL,
  `stock_id` int(11) DEFAULT NULL,
  `sector_id` int(11) DEFAULT NULL,
  `author_id` int(10) unsigned DEFAULT NULL,
  `status` enum('draft','published','scheduled','archived') DEFAULT 'draft',
  `is_featured` tinyint(1) DEFAULT 0,
  `is_breaking` tinyint(1) DEFAULT 0,
  `views` int(11) DEFAULT 0,
  `shares` int(11) DEFAULT 0,
  `comments_count` int(11) DEFAULT 0,
  `meta_title` varchar(255) DEFAULT NULL,
  `meta_description` text DEFAULT NULL,
  `meta_keywords` varchar(255) DEFAULT NULL,
  `published_at` timestamp NULL DEFAULT NULL,
  `scheduled_at` timestamp NULL DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `slug` (`slug`),
  KEY `idx_slug` (`slug`),
  KEY `idx_status` (`status`),
  KEY `idx_category` (`category_id`),
  KEY `idx_stock` (`stock_id`),
  KEY `idx_sector` (`sector_id`),
  KEY `idx_author` (`author_id`),
  KEY `idx_published_at` (`published_at`),
  KEY `idx_featured` (`is_featured`),
  KEY `idx_breaking` (`is_breaking`),
  KEY `idx_news_status_published` (`status`,`published_at`),
  KEY `idx_news_category_status` (`category_id`,`status`,`published_at`),
  KEY `idx_news_author_status` (`author_id`,`status`,`published_at`),
  FULLTEXT KEY `idx_search` (`title`,`content`),
  CONSTRAINT `news_old_ibfk_1` FOREIGN KEY (`category_id`) REFERENCES `categories_old` (`id`) ON DELETE SET NULL,
  CONSTRAINT `news_old_ibfk_2` FOREIGN KEY (`stock_id`) REFERENCES `stocks_old` (`id`) ON DELETE SET NULL,
  CONSTRAINT `news_old_ibfk_3` FOREIGN KEY (`sector_id`) REFERENCES `sectors` (`id`) ON DELETE SET NULL,
  CONSTRAINT `news_old_ibfk_4` FOREIGN KEY (`author_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=7 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.news_saved
CREATE TABLE IF NOT EXISTS `news_saved` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `user_id` int(10) unsigned NOT NULL,
  `news_id` int(11) NOT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_user_news_save` (`user_id`,`news_id`),
  KEY `news_id` (`news_id`),
  KEY `idx_user_news` (`user_id`,`news_id`),
  CONSTRAINT `news_saved_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=134 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.news_tags
CREATE TABLE IF NOT EXISTS `news_tags` (
  `news_id` int(11) NOT NULL,
  `tag_id` int(11) NOT NULL,
  PRIMARY KEY (`news_id`,`tag_id`),
  KEY `tag_id` (`tag_id`),
  CONSTRAINT `news_tags_ibfk_1` FOREIGN KEY (`news_id`) REFERENCES `news_old` (`id`) ON DELETE CASCADE,
  CONSTRAINT `news_tags_ibfk_2` FOREIGN KEY (`tag_id`) REFERENCES `tags` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.newsletter_subscribers
CREATE TABLE IF NOT EXISTS `newsletter_subscribers` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `email` varchar(100) NOT NULL,
  `name` varchar(100) DEFAULT NULL,
  `status` enum('subscribed','unsubscribed','pending') DEFAULT 'pending',
  `verification_token` varchar(100) DEFAULT NULL,
  `verified_at` timestamp NULL DEFAULT NULL,
  `subscribed_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `unsubscribed_at` timestamp NULL DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `email` (`email`),
  KEY `idx_email` (`email`),
  KEY `idx_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.page_views
CREATE TABLE IF NOT EXISTS `page_views` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `news_id` int(11) DEFAULT NULL,
  `user_id` int(10) unsigned DEFAULT NULL,
  `ip_address` varchar(45) DEFAULT NULL,
  `user_agent` text DEFAULT NULL,
  `referrer` varchar(500) DEFAULT NULL,
  `country` varchar(50) DEFAULT NULL,
  `device_type` varchar(20) DEFAULT NULL,
  `browser` varchar(50) DEFAULT NULL,
  `os` varchar(50) DEFAULT NULL,
  `viewed_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  KEY `user_id` (`user_id`),
  KEY `idx_news` (`news_id`),
  KEY `idx_date` (`viewed_at`),
  CONSTRAINT `page_views_ibfk_1` FOREIGN KEY (`news_id`) REFERENCES `news_old` (`id`) ON DELETE CASCADE,
  CONSTRAINT `page_views_ibfk_2` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=18 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.processing_stats
CREATE TABLE IF NOT EXISTS `processing_stats` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `stat_date` datetime NOT NULL,
  `pdfs_scraped` int(11) NOT NULL DEFAULT 0,
  `pdfs_downloaded` int(11) NOT NULL DEFAULT 0,
  `pdfs_extracted` int(11) NOT NULL DEFAULT 0,
  `articles_generated` int(11) NOT NULL DEFAULT 0,
  `duplicates_skipped` int(11) NOT NULL DEFAULT 0,
  `failures` int(11) NOT NULL DEFAULT 0,
  `retries` int(11) NOT NULL DEFAULT 0,
  `ocr_used_count` int(11) NOT NULL DEFAULT 0,
  `avg_generation_ms` float DEFAULT NULL,
  `total_tokens_used` int(11) NOT NULL DEFAULT 0,
  `updated_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `stat_date` (`stat_date`)
) ENGINE=InnoDB AUTO_INCREMENT=4950 DEFAULT CHARSET=utf8 COLLATE=utf8_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.retry_queue
CREATE TABLE IF NOT EXISTS `retry_queue` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `pdf_id` bigint(20) NOT NULL,
  `stage` varchar(50) NOT NULL,
  `attempt_number` int(11) NOT NULL,
  `max_attempts` int(11) NOT NULL,
  `error_type` varchar(100) DEFAULT NULL,
  `error_message` text DEFAULT NULL,
  `next_retry_at` datetime NOT NULL,
  `status` varchar(50) NOT NULL DEFAULT 'pending',
  `created_at` datetime NOT NULL,
  `resolved_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `ix_retry_queue_pdf_stage` (`pdf_id`,`stage`),
  KEY `ix_retry_queue_status_next` (`status`,`next_retry_at`),
  CONSTRAINT `retry_queue_ibfk_1` FOREIGN KEY (`pdf_id`) REFERENCES `scraped_pdfs` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=21 DEFAULT CHARSET=utf8 COLLATE=utf8_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.rss_feeds
CREATE TABLE IF NOT EXISTS `rss_feeds` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(150) NOT NULL,
  `url` varchar(500) NOT NULL,
  `category_id` int(11) DEFAULT NULL,
  `auto_publish` tinyint(1) DEFAULT 0,
  `sync_interval` int(11) DEFAULT 15 COMMENT 'Minutes',
  `last_synced` timestamp NULL DEFAULT NULL,
  `status` enum('active','inactive','error') DEFAULT 'active',
  `error_message` text DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  KEY `category_id` (`category_id`),
  KEY `idx_status` (`status`),
  CONSTRAINT `rss_feeds_ibfk_1` FOREIGN KEY (`category_id`) REFERENCES `categories_old` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.scraped_pdfs
CREATE TABLE IF NOT EXISTS `scraped_pdfs` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `pdf_url` varchar(2048) NOT NULL,
  `url_hash` varchar(64) NOT NULL COMMENT 'SHA-256 of pdf_url for fast dedup',
  `content_hash` varchar(64) DEFAULT NULL,
  `company_name` varchar(512) DEFAULT NULL,
  `symbol` varchar(50) DEFAULT NULL,
  `announcement_type` varchar(255) DEFAULT NULL,
  `announcement_date` datetime DEFAULT NULL,
  `status` varchar(50) NOT NULL DEFAULT 'pending',
  `local_path` varchar(1024) DEFAULT NULL COMMENT 'Absolute path on disk',
  `file_size_bytes` bigint(20) DEFAULT NULL,
  `download_attempts` int(11) NOT NULL DEFAULT 0,
  `last_error` text DEFAULT NULL,
  `extracted_text` longtext DEFAULT NULL COMMENT 'mediumtext',
  `ocr_used` tinyint(1) NOT NULL DEFAULT 0,
  `discovered_at` datetime NOT NULL,
  `downloaded_at` datetime DEFAULT NULL,
  `processed_at` datetime DEFAULT NULL,
  `updated_at` datetime NOT NULL,
  `extract_attempts` int(11) NOT NULL DEFAULT 0,
  `ai_attempts` int(11) NOT NULL DEFAULT 0,
  `next_retry_at` datetime DEFAULT NULL,
  `market_impact_score` int(11) DEFAULT NULL,
  `market_impact_grade` varchar(10) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `url_hash` (`url_hash`),
  KEY `ix_scraped_pdfs_symbol` (`symbol`),
  KEY `ix_scraped_pdfs_status` (`status`),
  KEY `ix_scraped_pdfs_discovered_at` (`discovered_at`)
) ENGINE=InnoDB AUTO_INCREMENT=1917 DEFAULT CHARSET=utf8 COLLATE=utf8_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.scraper_logs
CREATE TABLE IF NOT EXISTS `scraper_logs` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `pdf_id` bigint(20) DEFAULT NULL,
  `level` varchar(20) NOT NULL DEFAULT 'INFO',
  `stage` varchar(50) NOT NULL,
  `message` text NOT NULL,
  `extra_data` text DEFAULT NULL COMMENT 'JSON payload',
  `created_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  KEY `pdf_id` (`pdf_id`),
  KEY `ix_scraper_logs_level` (`level`),
  KEY `ix_scraper_logs_stage` (`stage`),
  KEY `ix_scraper_logs_created_at` (`created_at`),
  CONSTRAINT `scraper_logs_ibfk_1` FOREIGN KEY (`pdf_id`) REFERENCES `scraped_pdfs` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB AUTO_INCREMENT=85584 DEFAULT CHARSET=utf8 COLLATE=utf8_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.scraper_settings
CREATE TABLE IF NOT EXISTS `scraper_settings` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `key` varchar(100) NOT NULL,
  `value` text NOT NULL,
  `description` varchar(512) DEFAULT NULL,
  `updated_at` datetime NOT NULL,
  `is_encrypted` tinyint(1) NOT NULL DEFAULT 0,
  `updated_by` int(11) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `key` (`key`)
) ENGINE=InnoDB AUTO_INCREMENT=33 DEFAULT CHARSET=utf8 COLLATE=utf8_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.sectors
CREATE TABLE IF NOT EXISTS `sectors` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(100) NOT NULL,
  `slug` varchar(100) NOT NULL,
  `icon_class` varchar(50) DEFAULT NULL,
  `description` text DEFAULT NULL,
  `color` varchar(20) DEFAULT '#1d4ed8',
  `status` enum('active','inactive') DEFAULT 'active',
  `sort_order` int(11) DEFAULT 0,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  `followers` int(11) NOT NULL DEFAULT 0,
  PRIMARY KEY (`id`),
  UNIQUE KEY `slug` (`slug`),
  KEY `idx_slug` (`slug`),
  KEY `idx_status` (`status`)
) ENGINE=InnoDB AUTO_INCREMENT=21 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.settings
CREATE TABLE IF NOT EXISTS `settings` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `setting_key` varchar(100) NOT NULL,
  `setting_value` text DEFAULT NULL,
  `setting_group` varchar(50) DEFAULT 'general',
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `setting_key` (`setting_key`),
  KEY `idx_key` (`setting_key`),
  KEY `idx_group` (`setting_group`)
) ENGINE=InnoDB AUTO_INCREMENT=32 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.stock_price_history
CREATE TABLE IF NOT EXISTS `stock_price_history` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `stock_id` int(11) NOT NULL,
  `date` date NOT NULL,
  `open_price` decimal(12,2) DEFAULT NULL,
  `high_price` decimal(12,2) DEFAULT NULL,
  `low_price` decimal(12,2) DEFAULT NULL,
  `close_price` decimal(12,2) DEFAULT NULL,
  `volume` bigint(20) DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `unique_stock_date` (`stock_id`,`date`),
  KEY `idx_stock` (`stock_id`),
  KEY `idx_date` (`date`),
  CONSTRAINT `stock_price_history_ibfk_1` FOREIGN KEY (`stock_id`) REFERENCES `stocks_old` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.stocks
CREATE TABLE IF NOT EXISTS `stocks` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(255) DEFAULT NULL,
  `Symbol` varchar(50) DEFAULT NULL,
  `logo` varchar(255) DEFAULT NULL,
  `Sector` varchar(150) DEFAULT NULL,
  `status` varchar(50) DEFAULT 'active',
  `followers` int(11) DEFAULT 0,
  `watchlist_count` int(11) DEFAULT 0,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `Symbol` (`Symbol`),
  KEY `idx_symbol` (`Symbol`)
) ENGINE=InnoDB AUTO_INCREMENT=2262 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.stocks_old
CREATE TABLE IF NOT EXISTS `stocks_old` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(150) NOT NULL,
  `logo` varchar(255) DEFAULT NULL,
  `symbol` varchar(20) NOT NULL,
  `sector_id` int(11) DEFAULT NULL,
  `status` enum('active','inactive') DEFAULT 'active',
  `followers` int(11) DEFAULT 0,
  `watchlist_count` int(11) DEFAULT 0,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `symbol` (`symbol`),
  KEY `idx_symbol` (`symbol`),
  KEY `idx_sector` (`sector_id`),
  KEY `idx_status` (`status`),
  KEY `idx_stocks_sector_status` (`sector_id`,`status`),
  KEY `idx_stocks_symbol_status` (`symbol`,`status`),
  CONSTRAINT `stocks_old_ibfk_1` FOREIGN KEY (`sector_id`) REFERENCES `sectors` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB AUTO_INCREMENT=12 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.tags
CREATE TABLE IF NOT EXISTS `tags` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(50) NOT NULL,
  `slug` varchar(50) NOT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `slug` (`slug`),
  KEY `idx_slug` (`slug`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.user_sectors
CREATE TABLE IF NOT EXISTS `user_sectors` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `sector_id` int(11) NOT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `user_sector` (`user_id`,`sector_id`),
  KEY `idx_user` (`user_id`),
  KEY `idx_sector` (`sector_id`)
) ENGINE=InnoDB AUTO_INCREMENT=106 DEFAULT CHARSET=utf8 COLLATE=utf8_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.user_seen_news
CREATE TABLE IF NOT EXISTS `user_seen_news` (
  `user_id` int(11) NOT NULL,
  `news_id` int(11) NOT NULL,
  `seen_at` datetime NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`user_id`,`news_id`),
  KEY `idx_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.user_sessions
CREATE TABLE IF NOT EXISTS `user_sessions` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(10) unsigned NOT NULL,
  `session_token` varchar(255) NOT NULL,
  `ip_address` varchar(45) DEFAULT NULL,
  `user_agent` text DEFAULT NULL,
  `device_type` varchar(50) DEFAULT NULL,
  `browser` varchar(50) DEFAULT NULL,
  `os` varchar(50) DEFAULT NULL,
  `location` varchar(100) DEFAULT NULL,
  `is_current` tinyint(1) DEFAULT 0,
  `last_activity` timestamp NOT NULL DEFAULT current_timestamp(),
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `expires_at` timestamp NOT NULL DEFAULT '0000-00-00 00:00:00',
  PRIMARY KEY (`id`),
  UNIQUE KEY `session_token` (`session_token`),
  KEY `idx_user` (`user_id`),
  KEY `idx_token` (`session_token`),
  CONSTRAINT `user_sessions_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=286 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.users
CREATE TABLE IF NOT EXISTS `users` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `first_name` varchar(50) NOT NULL DEFAULT '',
  `last_name` varchar(50) NOT NULL DEFAULT '',
  `username` varchar(60) NOT NULL,
  `email` varchar(200) NOT NULL,
  `phone` varchar(20) DEFAULT NULL,
  `password` varchar(255) NOT NULL,
  `avatar` varchar(300) DEFAULT NULL,
  `bio` text DEFAULT NULL,
  `city` varchar(100) DEFAULT NULL,
  `role` enum('admin','editor','author','subscriber') DEFAULT 'subscriber',
  `status` enum('active','pending','suspended') DEFAULT 'pending',
  `login_attempts` int(11) DEFAULT 0,
  `locked_until` timestamp NULL DEFAULT NULL,
  `remember_token` varchar(100) DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `last_login` timestamp NULL DEFAULT NULL,
  `location` varchar(100) DEFAULT NULL,
  `website` varchar(255) DEFAULT NULL,
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  `last_watchlist_view` timestamp NULL DEFAULT NULL,
  `last_comments_view` timestamp NULL DEFAULT NULL,
  `plain_password` varchar(255) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `username` (`username`),
  UNIQUE KEY `email` (`email`),
  KEY `idx_email` (`email`),
  KEY `idx_username` (`username`)
) ENGINE=InnoDB AUTO_INCREMENT=26 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.users_old
CREATE TABLE IF NOT EXISTS `users_old` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `first_name` varchar(50) NOT NULL,
  `last_name` varchar(50) NOT NULL,
  `email` varchar(100) NOT NULL,
  `password` varchar(255) NOT NULL,
  `phone` varchar(20) DEFAULT NULL,
  `avatar` varchar(255) DEFAULT NULL,
  `role` enum('admin','editor','author','subscriber') DEFAULT 'subscriber',
  `status` enum('active','pending','suspended') DEFAULT 'pending',
  `bio` text DEFAULT NULL,
  `location` varchar(100) DEFAULT NULL,
  `website` varchar(255) DEFAULT NULL,
  `email_verified_at` timestamp NULL DEFAULT NULL,
  `last_login` timestamp NULL DEFAULT NULL,
  `login_attempts` int(11) DEFAULT 0,
  `locked_until` timestamp NULL DEFAULT NULL,
  `remember_token` varchar(100) DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `email` (`email`),
  KEY `idx_email` (`email`),
  KEY `idx_role` (`role`),
  KEY `idx_status` (`status`)
) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.watchlist
CREATE TABLE IF NOT EXISTS `watchlist` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `user_id` int(10) unsigned NOT NULL,
  `stock_id` int(10) unsigned NOT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_user_stock` (`user_id`,`stock_id`),
  KEY `stock_id` (`stock_id`),
  CONSTRAINT `watchlist_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=228 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Data exporting was unselected.

-- Dumping structure for table llqzqipe_finance.worker_state
CREATE TABLE IF NOT EXISTS `worker_state` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `worker_id` varchar(50) NOT NULL,
  `status` varchar(50) NOT NULL DEFAULT 'idle',
  `current_stage` varchar(50) DEFAULT NULL,
  `current_pdf_id` bigint(20) DEFAULT NULL,
  `current_pdf_symbol` varchar(50) DEFAULT NULL,
  `last_heartbeat` datetime DEFAULT NULL,
  `started_at` datetime DEFAULT NULL,
  `pipeline_run_count` int(11) NOT NULL DEFAULT 0,
  `last_run_summary` text DEFAULT NULL,
  `updated_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `worker_id` (`worker_id`)
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8 COLLATE=utf8_general_ci;

-- Data exporting was unselected.

-- Dumping structure for trigger llqzqipe_finance.tr_news_before_insert
SET @OLDTMP_SQL_MODE=@@SQL_MODE, SQL_MODE='';
DELIMITER //
CREATE TRIGGER IF NOT EXISTS `tr_news_before_insert` BEFORE INSERT ON `news_old` FOR EACH ROW
BEGIN
  IF NEW.slug IS NULL OR NEW.slug = '' THEN
    SET NEW.slug = LOWER(REPLACE(REPLACE(NEW.title, ' ', '-'), '  ', '-'));
  END IF;
END//
DELIMITER ;
SET SQL_MODE=@OLDTMP_SQL_MODE;

/*!40103 SET TIME_ZONE=IFNULL(@OLD_TIME_ZONE, 'system') */;
/*!40101 SET SQL_MODE=IFNULL(@OLD_SQL_MODE, '') */;
/*!40014 SET FOREIGN_KEY_CHECKS=IFNULL(@OLD_FOREIGN_KEY_CHECKS, 1) */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40111 SET SQL_NOTES=IFNULL(@OLD_SQL_NOTES, 1) */;
