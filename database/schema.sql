-- 1. Create the Database
CREATE DATABASE HealthAppDB;
GO

USE HealthAppDB;
GO

-- 2. Create Users Table
CREATE TABLE Users (
    id INT IDENTITY(1,1) PRIMARY KEY,
    username NVARCHAR(50) NOT NULL UNIQUE,
    password_hash NVARCHAR(255) NOT NULL
);
GO

-- 3. Create Documents Table
CREATE TABLE Documents (
    id INT IDENTITY(1,1) PRIMARY KEY,
    filename NVARCHAR(255) NOT NULL,
    upload_date DATETIME DEFAULT GETDATE(),
    user_id INT FOREIGN KEY REFERENCES Users(id)
);
GO

-- 4. Create Questions Table
CREATE TABLE Questions (
    id INT IDENTITY(1,1) PRIMARY KEY,
    question_text NVARCHAR(MAX) NOT NULL,
    asked_date DATETIME DEFAULT GETDATE(),
    user_id INT FOREIGN KEY REFERENCES Users(id),
    source_doc_id INT NULL -- Nullable if adhoc, or linked to specific doc
);
GO

-- 5. Create Answers Table
CREATE TABLE Answers (
    id INT IDENTITY(1,1) PRIMARY KEY,
    answer_text NVARCHAR(MAX),
    confidence_score FLOAT,
    sources NVARCHAR(MAX), -- JSON or text string of pages/docs used
    is_correct BIT DEFAULT 0, -- Feedback mechanism
    question_id INT FOREIGN KEY REFERENCES Questions(id)
);
GO