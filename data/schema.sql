/*
    Synthetic example schema (AdventureWorks-style, written from scratch).
    All names and values are fictional. No real data.
*/

CREATE TABLE dbo.Customer
(
    CustomerId      INT IDENTITY(1,1) NOT NULL,
    FirstName       NVARCHAR(50)  NOT NULL,
    LastName        NVARCHAR(50)  NOT NULL,
    Email           NVARCHAR(256) NULL,      -- sensitive
    Phone           NVARCHAR(25)  NULL,      -- sensitive
    NationalId      NVARCHAR(20)  NULL,      -- sensitive
    City            NVARCHAR(50)  NULL,
    Region          NVARCHAR(50)  NULL,
    CreatedAt       DATETIME2(0)  NOT NULL CONSTRAINT DF_Customer_CreatedAt DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT PK_Customer PRIMARY KEY CLUSTERED (CustomerId)
);

CREATE NONCLUSTERED INDEX IX_Customer_LastName ON dbo.Customer (LastName, FirstName);
CREATE NONCLUSTERED INDEX IX_Customer_Region   ON dbo.Customer (Region);

CREATE TABLE dbo.Product
(
    ProductId       INT IDENTITY(1,1) NOT NULL,
    ProductNumber   NVARCHAR(25)  NOT NULL,
    Name            NVARCHAR(100) NOT NULL,
    Category        NVARCHAR(50)  NOT NULL,
    Color           NVARCHAR(15)  NULL,
    ListPrice       DECIMAL(19,4) NOT NULL,
    StandardCost    DECIMAL(19,4) NOT NULL,
    Weight          DECIMAL(8,2)  NULL,
    Description     NVARCHAR(MAX) NULL,
    ThumbnailPhoto  VARBINARY(MAX) NULL,
    IsDiscontinued  BIT NOT NULL CONSTRAINT DF_Product_IsDiscontinued DEFAULT (0),
    CONSTRAINT PK_Product PRIMARY KEY CLUSTERED (ProductId),
    CONSTRAINT UQ_Product_ProductNumber UNIQUE (ProductNumber)
);

CREATE TABLE dbo.SalesOrderHeader
(
    SalesOrderId    INT IDENTITY(1,1) NOT NULL,
    CustomerId      INT NOT NULL,
    OrderDate       DATETIME2(0)  NOT NULL,   -- intentionally no index
    ShipDate        DATETIME2(0)  NULL,
    Status          TINYINT       NOT NULL,   -- 1 Pending, 2 Approved, 3 Shipped, 4 Cancelled, 5 Delivered
    SubTotal        DECIMAL(19,4) NOT NULL,
    TaxAmt          DECIMAL(19,4) NOT NULL,
    Freight         DECIMAL(19,4) NOT NULL,
    TotalDue        DECIMAL(19,4) NOT NULL,
    ModifiedAt      DATETIME2(0)  NOT NULL CONSTRAINT DF_SOH_ModifiedAt DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT PK_SalesOrderHeader PRIMARY KEY CLUSTERED (SalesOrderId),
    CONSTRAINT FK_SOH_Customer FOREIGN KEY (CustomerId) REFERENCES dbo.Customer (CustomerId)
);

CREATE NONCLUSTERED INDEX IX_SOH_CustomerId ON dbo.SalesOrderHeader (CustomerId);

CREATE TABLE dbo.SalesOrderDetail
(
    SalesOrderDetailId INT IDENTITY(1,1) NOT NULL,
    SalesOrderId    INT NOT NULL,
    ProductId       INT NOT NULL,
    OrderQty        SMALLINT      NOT NULL,
    UnitPrice       DECIMAL(19,4) NOT NULL,
    UnitPriceDiscount DECIMAL(19,4) NOT NULL CONSTRAINT DF_SOD_Discount DEFAULT (0),
    LineTotal       AS (OrderQty * UnitPrice * (1 - UnitPriceDiscount)),
    CONSTRAINT PK_SalesOrderDetail PRIMARY KEY CLUSTERED (SalesOrderDetailId),
    CONSTRAINT FK_SOD_Header  FOREIGN KEY (SalesOrderId) REFERENCES dbo.SalesOrderHeader (SalesOrderId),
    CONSTRAINT FK_SOD_Product FOREIGN KEY (ProductId)    REFERENCES dbo.Product (ProductId)
);

CREATE NONCLUSTERED INDEX IX_SOD_SalesOrderId ON dbo.SalesOrderDetail (SalesOrderId);

CREATE TABLE dbo.OrderStatusHistory
(
    OrderStatusHistoryId INT IDENTITY(1,1) NOT NULL,
    SalesOrderId    INT NOT NULL,
    OldStatus       TINYINT NOT NULL,
    NewStatus       TINYINT NOT NULL,
    ChangedAt       DATETIME2(0) NOT NULL CONSTRAINT DF_OSH_ChangedAt DEFAULT (SYSUTCDATETIME()),
    ChangedBy       NVARCHAR(128) NOT NULL CONSTRAINT DF_OSH_ChangedBy DEFAULT (SUSER_SNAME()),
    CONSTRAINT PK_OrderStatusHistory PRIMARY KEY CLUSTERED (OrderStatusHistoryId),
    CONSTRAINT FK_OSH_Header FOREIGN KEY (SalesOrderId) REFERENCES dbo.SalesOrderHeader (SalesOrderId)
);

CREATE NONCLUSTERED INDEX IX_OSH_SalesOrderId ON dbo.OrderStatusHistory (SalesOrderId);
