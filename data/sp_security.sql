/*
    Synthetic example: legacy customer search procedure.
    Fictional schema and data, written for the SQL Modernization demo.
    Callers (the customer-service search screen) display name and city only.
*/
CREATE PROCEDURE dbo.usp_SearchCustomers
    @Name   NVARCHAR(100),
    @SortBy NVARCHAR(50)
WITH EXECUTE AS OWNER
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @sql NVARCHAR(MAX);
    DECLARE @AuditPassword NVARCHAR(50) = N'Fake#Passw0rd!2024';

    IF @SortBy IS NULL OR @SortBy = N''
        SET @SortBy = N'LastName';

    SET @sql = N'SELECT CustomerId, FirstName, LastName, City, Email, Phone, NationalId '
             + N'FROM dbo.Customer '
             + N'WHERE LastName LIKE ''%' + @Name + N'%'' '
             + N'OR FirstName LIKE ''%' + @Name + N'%'' '
             + N'ORDER BY ' + @SortBy;

    EXEC(@sql);

    EXEC dbo.usp_WriteSearchAudit
        @ServiceUser = N'svc_search_demo',
        @ServicePassword = @AuditPassword,
        @SearchTerm = @Name;
END
GO
