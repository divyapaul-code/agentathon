/*
    Synthetic example: legacy order status update procedure.
    Fictional schema and data, written for the SQL Modernization demo.
*/
CREATE PROCEDURE dbo.sp_UpdateOrderStatus
    @OrderId   INT,
    @NewStatus TINYINT
AS
BEGIN
    DECLARE @OldStatus TINYINT;
    DECLARE @CustomerName NVARCHAR(101);

    SELECT @OldStatus = h.Status,
           @CustomerName = c.FirstName + N' ' + c.LastName
    FROM dbo.SalesOrderHeader h, dbo.Customer c
    WHERE h.CustomerId = c.CustomerId
      AND h.SalesOrderId = @OrderId;

    PRINT 'Updating order ' + CAST(@OrderId AS VARCHAR(10)) + ' for ' + @CustomerName;

    IF @OldStatus IS NULL
    BEGIN
        RAISERROR('Order not found', 16, 1);
        RETURN 1;
    END

    IF @OldStatus = 4 OR @OldStatus = 5
    BEGIN
        RAISERROR('Order is closed and cannot change status', 16, 1);
        RETURN 2;
    END

    IF @NewStatus = 3
        UPDATE dbo.SalesOrderHeader
        SET Status = @NewStatus,
            ShipDate = SYSUTCDATETIME(),
            ModifiedAt = SYSUTCDATETIME()
        WHERE SalesOrderId = @OrderId;
    ELSE
        UPDATE dbo.SalesOrderHeader
        SET Status = @NewStatus,
            ModifiedAt = SYSUTCDATETIME()
        WHERE SalesOrderId = @OrderId;

    IF @@ERROR <> 0
    BEGIN
        RAISERROR('Update of SalesOrderHeader failed', 16, 1);
        RETURN 3;
    END

    PRINT 'Header updated, writing history';

    INSERT INTO dbo.OrderStatusHistory (SalesOrderId, OldStatus, NewStatus)
    VALUES (@OrderId, @OldStatus, @NewStatus);

    IF @@ERROR <> 0
    BEGIN
        RAISERROR('Insert into OrderStatusHistory failed', 16, 1);
        RETURN 4;
    END

    PRINT 'Done';
    RETURN 0;
END
GO
