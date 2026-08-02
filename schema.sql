-- ⚠️ DEMO CREDENTIALS — seed users use weak passwords (admin123, user123)
-- These are for local development only. Do not use in production.
CREATE DATABASE IF NOT EXISTS library_db
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE library_db;

-- ─────────────────────────────────────────
-- USERS table
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    username      VARCHAR(50)  NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    email         VARCHAR(100) NOT NULL UNIQUE,
    full_name     VARCHAR(100) NOT NULL,
    role          ENUM('user', 'admin') NOT NULL DEFAULT 'user',
    is_active     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                  ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- BOOKS table
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS books (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    isbn            VARCHAR(20)  NOT NULL UNIQUE,
    title           VARCHAR(255) NOT NULL,
    author          VARCHAR(255) NOT NULL,
    genre           VARCHAR(100),
    publisher       VARCHAR(255),
    publish_year    YEAR,
    total_copies    INT NOT NULL DEFAULT 1,
    available_copies INT NOT NULL DEFAULT 1,
    description     TEXT,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT chk_copies CHECK (available_copies >= 0),
    CONSTRAINT chk_total  CHECK (total_copies >= 0)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- BORROW_RECORDS table
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS borrow_records (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    user_id       INT NOT NULL,
    book_id       INT NOT NULL,
    borrowed_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    due_date      DATETIME NOT NULL,
    returned_at   DATETIME,
    status        ENUM('borrowed', 'returned', 'overdue') NOT NULL DEFAULT 'borrowed',
    FOREIGN KEY (user_id) REFERENCES users(id)  ON DELETE CASCADE,
    FOREIGN KEY (book_id) REFERENCES books(id)  ON DELETE CASCADE,
    INDEX idx_user_id   (user_id),
    INDEX idx_book_id   (book_id),
    INDEX idx_status    (status)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- RESERVATIONS table
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS reservations (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    user_id      INT NOT NULL,
    book_id      INT NOT NULL,
    reserved_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    notified_at  DATETIME,
    status       ENUM('waiting', 'notified', 'fulfilled', 'cancelled')
                 NOT NULL DEFAULT 'waiting',
    FOREIGN KEY (user_id) REFERENCES users(id)  ON DELETE CASCADE,
    FOREIGN KEY (book_id) REFERENCES books(id)  ON DELETE CASCADE,
    UNIQUE KEY uq_user_book (user_id, book_id),
    INDEX idx_book_status (book_id, status)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- SYSTEM_LOGS table
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS system_logs (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    service    VARCHAR(50)  NOT NULL,
    level      ENUM('INFO', 'WARNING', 'ERROR', 'DEBUG') NOT NULL DEFAULT 'INFO',
    message    TEXT NOT NULL,
    metadata   JSON,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_service    (service),
    INDEX idx_level      (level),
    INDEX idx_created_at (created_at)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- HEARTBEATS table
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS heartbeats (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    service_name VARCHAR(50) NOT NULL UNIQUE,
    port         INT NOT NULL,
    status       ENUM('UP', 'DOWN') NOT NULL DEFAULT 'UP',
    last_seen    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                 ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- SEED DATA
-- ─────────────────────────────────────────

-- Admin user  (password = "admin123"  SHA-256 hashed)
INSERT IGNORE INTO users (username, password_hash, email, full_name, role) VALUES
('admin',
 SHA2('admin123', 256),
 'admin@library.com',
 'System Administrator',
 'admin');

-- Regular users (password = "user123"  SHA-256 hashed)
INSERT IGNORE INTO users (username, password_hash, email, full_name, role) VALUES
('alice',  SHA2('user123', 256), 'alice@example.com',  'Alice Johnson',  'user'),
('bob',    SHA2('user123', 256), 'bob@example.com',    'Bob Smith',      'user'),
('charlie',SHA2('user123', 256), 'charlie@example.com','Charlie Brown',  'user');

-- Sample books
INSERT IGNORE INTO books (isbn, title, author, genre, publisher, publish_year, total_copies, available_copies, description) VALUES
('978-0-06-112008-4', 'To Kill a Mockingbird', 'Harper Lee',        'Fiction',       'HarperCollins', 1960, 3, 3, 'A novel about racial injustice and moral growth in the American South.'),
('978-0-7432-7356-5', '1984',                  'George Orwell',     'Dystopian',     'Secker & Warburg', 1949, 2, 2, 'A dystopian social science fiction novel.'),
('978-0-7432-7357-2', 'The Great Gatsby',      'F. Scott Fitzgerald','Classic',      'Scribner',      1925, 2, 2, 'A novel about the Jazz Age in the United States.'),
('978-0-316-76948-0', 'The Catcher in the Rye','J.D. Salinger',     'Fiction',       'Little, Brown', 1951, 2, 2, 'A story about teenage angst and alienation.'),
('978-0-7432-7358-9', 'Brave New World',       'Aldous Huxley',     'Dystopian',     'Chatto & Windus',1932, 3, 3, 'A dystopian novel set in a futuristic world state.'),
('978-0-14-028329-7', 'Of Mice and Men',       'John Steinbeck',    'Fiction',       'Covici Friede', 1937, 2, 2, 'A novella about two displaced migrant ranch workers.'),
('978-0-06-093546-9', 'To Kill a Mockingbird 2','Harper Lee',       'Fiction',       'HarperCollins', 2015, 1, 1, 'Go Set a Watchman, a companion novel.'),
('978-1-5011-1673-0', 'The Martian',           'Andy Weir',         'Sci-Fi',        'Crown',         2011, 3, 3, 'An astronaut stranded on Mars must survive.'),
('978-0-525-55360-5', 'The Hate U Give',       'Angie Thomas',      'Young Adult',   'Balzer + Bray', 2017, 2, 2, 'A story about a teen witnessing police violence.'),
('978-0-385-54734-9', 'Where the Crawdads Sing','Delia Owens',      'Mystery',       'G.P. Putnam',   2018, 2, 2, 'A mystery set in the marshlands of North Carolina.');

-- Initial heartbeat entries
INSERT IGNORE INTO heartbeats (service_name, port, status) VALUES
('BookService-1',     8001, 'DOWN'),
('BookService-2',     8002, 'DOWN'),
('UserService',       8003, 'DOWN'),
('BorrowService',     8004, 'DOWN'),
('NotificationService',8005,'DOWN'),
('LoadBalancer',      8000, 'DOWN');

USE library_db;
SELECT table_name, table_rows 
FROM information_schema.tables 
WHERE table_schema = 'library_db';

SHOW MASTER STATUS;

DROP USER 'replicator'@'localhost';

-- ⚠️ DEMO ONLY — change this password before any real deployment
CREATE USER 'replicator'@'localhost' IDENTIFIED WITH mysql_native_password BY 'CHANGE_ME';

GRANT REPLICATION SLAVE ON *.* TO 'replicator'@'localhost';

FLUSH PRIVILEGES;

USE library_db;
INSERT INTO books (isbn, title, author, genre, total_copies, available_copies) 
VALUES ('978-TEST-002', 'Replication Test Book', 'Test Author', 'Test', 1, 1);
SELECT * FROM books WHERE isbn = '978-TEST-001';
USE library_db;
DELETE FROM books WHERE isbn IN ('978-TEST-001', '978-TEST-002');