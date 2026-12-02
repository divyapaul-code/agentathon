/*
    Synthetic example: legacy sales report procedure.
    Fictional schema and data, written for the SQL Modernization demo.
*/
CREATE PROCEDURE dbo.usp_GetSalesReportByYear
    @Year   INT,
    @Region VARCHAR(50)
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @CustomerId INT;
    DECLARE @CustomerTotal DECIMAL(19,4);

    CREATE TABLE #CustomerTotals
    (
        CustomerId   INT,
        CustomerName NVARCHAR(101),
        OrderCount   INT,
        TotalSales   DECIMAL(19,4)
    );

    DECLARE customer_cursor CURSOR FOR
        SELECT CustomerId
        FROM dbo.Customer
        WHERE Region = @Region;

    OPEN customer_cursor;
    FETCH NEXT FROM customer_cursor INTO @CustomerId;

    WHILE @@FETCH_STATUS = 0
    BEGIN
        SELECT @CustomerTotal = SUM(TotalDue)
        FROM dbo.SalesOrderHeader
        WHERE CustomerId = @CustomerId
          AND YEAR(OrderDate) = @Year;

        INSERT INTO #CustomerTotals (CustomerId, CustomerName, OrderCount, TotalSales)
        SELECT c.CustomerId,
               c.FirstName + N' ' + c.LastName,
               (SELECT COUNT(*)
                FROM dbo.SalesOrderHeader h
                WHERE h.CustomerId = c.CustomerId
                  AND YEAR(h.OrderDate) = @Year),
               ISNULL(@CustomerTotal, 0)
        FROM dbo.Customer c
        WHERE c.CustomerId = @CustomerId;

        FETCH NEXT FROM customer_cursor INTO @CustomerId;
    END

    CLOSE customer_cursor;
    DEALLOCATE customer_cursor;

    SELECT CustomerId, CustomerName, OrderCount, TotalSales
    FROM #CustomerTotals
    WHERE TotalSales > 0
    ORDER BY TotalSales DESC;

    SELECT *
    FROM dbo.Product p
    WHERE p.ProductId IN (SELECT d.ProductId
                          FROM dbo.SalesOrderDetail d
                          JOIN dbo.SalesOrderHeader h ON h.SalesOrderId = d.SalesOrderId
                          JOIN dbo.Customer c ON c.CustomerId = h.CustomerId
                          WHERE c.Region = @Region
                            AND YEAR(h.OrderDate) = @Year);

    DROP TABLE #CustomerTotals;
END
GO
