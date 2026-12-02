# Company T-SQL Standards (synthetic)

Fictional standards used by the SQL Modernization agents through File Search.
Each rule has a `rule_id`. Cite the `rule_id` in findings. Some rules apply only in narrow cases; do not cite a rule whose scope does not match the code.

## PERF-001: Avoid cursors and row-by-row loops

- **rule_id:** PERF-001
- **severity:** high
- **why it matters:** Cursors and WHILE loops process one row at a time and scale linearly with row count. Set-based statements let the optimizer choose joins and parallelism.

Bad:

```sql
DECLARE c CURSOR FOR SELECT CustomerId FROM dbo.Customer;
OPEN c; FETCH NEXT FROM c INTO @Id;
WHILE @@FETCH_STATUS = 0
BEGIN
    SELECT @Total = SUM(TotalDue) FROM dbo.SalesOrderHeader WHERE CustomerId = @Id;
    FETCH NEXT FROM c INTO @Id;
END
```

Good:

```sql
SELECT h.CustomerId, SUM(h.TotalDue) AS TotalSales
FROM dbo.SalesOrderHeader AS h
GROUP BY h.CustomerId;
```

## PERF-002: Write sargable predicates

- **rule_id:** PERF-002
- **severity:** high
- **why it matters:** Wrapping a column in a function (YEAR, CONVERT, ISNULL, LEFT) prevents index seeks and forces a scan. Compare the bare column with a range instead.

Bad:

```sql
WHERE YEAR(OrderDate) = @Year
```

Good:

```sql
WHERE OrderDate >= DATEFROMPARTS(@Year, 1, 1)
  AND OrderDate <  DATEFROMPARTS(@Year + 1, 1, 1)
```

## PERF-003: Do not use SELECT *

- **rule_id:** PERF-003
- **severity:** medium
- **why it matters:** SELECT * returns columns the caller does not need (including large LOB columns), breaks when the table changes, and prevents covering indexes.

Bad:

```sql
SELECT * FROM dbo.Product;
```

Good:

```sql
SELECT ProductId, ProductNumber, Name, Category, ListPrice FROM dbo.Product;
```

## PERF-004: Avoid per-row subqueries and scalar functions

- **rule_id:** PERF-004
- **severity:** medium
- **why it matters:** Correlated subqueries in the SELECT list and scalar user-defined functions can execute once per output row. Use joins, GROUP BY or window functions.

Bad:

```sql
SELECT c.CustomerId,
       (SELECT COUNT(*) FROM dbo.SalesOrderHeader h WHERE h.CustomerId = c.CustomerId) AS OrderCount
FROM dbo.Customer c;
```

Good:

```sql
SELECT c.CustomerId, COUNT(h.SalesOrderId) AS OrderCount
FROM dbo.Customer AS c
LEFT JOIN dbo.SalesOrderHeader AS h ON h.CustomerId = c.CustomerId
GROUP BY c.CustomerId;
```

## PERF-005: Avoid implicit conversions

- **rule_id:** PERF-005
- **severity:** medium
- **why it matters:** Parameters and variables must use the same data type as the column they are compared with. Mismatches (VARCHAR vs NVARCHAR, INT vs string) cause implicit conversions, wrong cardinality estimates, possible scans, and data loss for Unicode values.

Bad:

```sql
@Region VARCHAR(50) ... WHERE Region = @Region   -- Region is NVARCHAR(50)
```

Good:

```sql
@Region NVARCHAR(50) ... WHERE Region = @Region
```

## SEC-001: Parameterize dynamic SQL

- **rule_id:** SEC-001
- **severity:** high
- **why it matters:** Concatenating caller input into a SQL string allows SQL injection. Pass values as parameters. Identifiers that cannot be parameterized (ORDER BY column, table name) must be validated against an allow-list or mapped with CASE, and quoted with QUOTENAME.

Bad:

```sql
SET @sql = N'... WHERE LastName LIKE ''%' + @Name + N'%'' ORDER BY ' + @SortBy;
```

Good:

```sql
SET @sql = N'... WHERE LastName LIKE @Pattern ORDER BY '
         + CASE @SortBy WHEN N'City' THEN N'City' ELSE N'LastName' END;
EXEC sys.sp_executesql @sql, N'@Pattern NVARCHAR(102)', @Pattern = @Pattern;
```

## SEC-002: Use sp_executesql, not EXEC(@sql)

- **rule_id:** SEC-002
- **severity:** high
- **why it matters:** EXEC(@sql) cannot take parameters, so it encourages concatenation and gives poor plan reuse. sys.sp_executesql supports typed parameters.

Bad:

```sql
EXEC(@sql);
```

Good:

```sql
EXEC sys.sp_executesql @sql, N'@Name NVARCHAR(100)', @Name = @Name;
```

## SEC-003: Avoid EXECUTE AS OWNER unless justified

- **rule_id:** SEC-003
- **severity:** high
- **why it matters:** EXECUTE AS OWNER runs the module with the owner's permissions (often dbo). Combined with dynamic SQL this lets an attacker act with elevated rights. Grant the caller EXECUTE on the procedure and rely on ownership chaining; document any exception.

Bad:

```sql
CREATE PROCEDURE dbo.usp_Search ... WITH EXECUTE AS OWNER AS ...
```

Good:

```sql
CREATE PROCEDURE dbo.usp_Search ... AS ...   -- GRANT EXECUTE ON dbo.usp_Search TO app_role;
```

## SEC-004: Return only the sensitive columns the caller needs

- **rule_id:** SEC-004
- **severity:** high
- **why it matters:** Columns such as NationalId, Email and Phone are personal data. Return them only when the caller's use case requires them, and mask them otherwise (dynamic data masking or explicit masking in the query).

Bad:

```sql
SELECT CustomerId, FirstName, LastName, City, Email, Phone, NationalId FROM dbo.Customer;
```

Good:

```sql
SELECT CustomerId, FirstName, LastName, City FROM dbo.Customer;
```

## SEC-005: No hard-coded secrets

- **rule_id:** SEC-005
- **severity:** high
- **why it matters:** Passwords, keys and connection strings in code end up in source control, backups and plan caches. Use managed identities, credentials stored in the server, or a secret store.

Bad:

```sql
DECLARE @Password NVARCHAR(50) = N'Secret123';
```

Good:

```sql
-- Use a database-scoped credential or a managed identity; no secret in code.
```

## MAINT-001: Use TRY/CATCH with THROW

- **rule_id:** MAINT-001
- **severity:** medium
- **why it matters:** @@ERROR must be checked after every statement and is easy to get wrong. RAISERROR is legacy. TRY/CATCH with THROW preserves the original error number and message.

Bad:

```sql
UPDATE ...;
IF @@ERROR <> 0 BEGIN RAISERROR('Update failed', 16, 1); RETURN 1; END
```

Good:

```sql
BEGIN TRY
    UPDATE ...;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;
```

## MAINT-002: Use explicit transactions with SET XACT_ABORT ON

- **rule_id:** MAINT-002
- **severity:** high
- **why it matters:** When a procedure modifies more than one table, a failure part-way leaves data inconsistent. Wrap the changes in one explicit transaction and set XACT_ABORT ON so any error rolls everything back.

Bad:

```sql
UPDATE dbo.SalesOrderHeader ...;
INSERT INTO dbo.OrderStatusHistory ...;
```

Good:

```sql
SET XACT_ABORT ON;
BEGIN TRANSACTION;
    UPDATE dbo.SalesOrderHeader ...;
    INSERT INTO dbo.OrderStatusHistory ...;
COMMIT TRANSACTION;
```

## MAINT-003: Start procedures with SET NOCOUNT ON

- **rule_id:** MAINT-003
- **severity:** low
- **why it matters:** Without SET NOCOUNT ON every statement sends a 'rows affected' message, which adds network traffic and can confuse some client libraries.

Bad:

```sql
CREATE PROCEDURE dbo.usp_X AS
BEGIN
    UPDATE ...
```

Good:

```sql
CREATE PROCEDURE dbo.usp_X AS
BEGIN
    SET NOCOUNT ON;
    UPDATE ...
```

## MAINT-004: Use ANSI JOIN syntax

- **rule_id:** MAINT-004
- **severity:** medium
- **why it matters:** Comma-separated tables with join conditions in WHERE are harder to read, make accidental cross joins easy, and mix join logic with filters.

Bad:

```sql
FROM dbo.SalesOrderHeader h, dbo.Customer c
WHERE h.CustomerId = c.CustomerId
```

Good:

```sql
FROM dbo.SalesOrderHeader AS h
INNER JOIN dbo.Customer AS c ON c.CustomerId = h.CustomerId
```

## MAINT-005: Use named constants or lookup tables, not magic numbers

- **rule_id:** MAINT-005
- **severity:** low
- **why it matters:** Literal status codes (3, 4, 5) hide business meaning and must be changed in many places. Use a lookup table (e.g. dbo.OrderStatus) or clearly named variables.

Bad:

```sql
IF @OldStatus = 4 OR @OldStatus = 5
```

Good:

```sql
DECLARE @StatusCancelled TINYINT = 4, @StatusDelivered TINYINT = 5;
IF @OldStatus IN (@StatusCancelled, @StatusDelivered)
```

## MAINT-006: Do not use the sp_ prefix

- **rule_id:** MAINT-006
- **severity:** low
- **why it matters:** SQL Server looks for sp_ procedures in master first, which costs a lookup and risks name clashes with system procedures. Company standard: user procedures use the usp_ prefix.

Bad:

```sql
CREATE PROCEDURE dbo.sp_UpdateOrderStatus
```

Good:

```sql
CREATE PROCEDURE dbo.usp_UpdateOrderStatus
```

## MAINT-007: No PRINT debugging

- **rule_id:** MAINT-007
- **severity:** low
- **why it matters:** PRINT output is lost in most applications, adds messages to the stream and clutters production code. Use a logging table or remove it.

Bad:

```sql
PRINT 'Updating order ' + CAST(@OrderId AS VARCHAR(10));
```

Good:

```sql
-- remove, or INSERT INTO dbo.ProcLog (...) when logging is required
```

## PERF-006: Partition very large fact tables by date

- **rule_id:** PERF-006
- **severity:** low
- **why it matters:** Applies only to tables above 500 million rows that need partition switching or partition elimination for archiving. Does not apply to OLTP tables of normal size.

Bad:

```sql
-- 2 billion row fact table on a single filegroup
```

Good:

```sql
CREATE PARTITION FUNCTION pf_OrderYear (DATE) AS RANGE RIGHT FOR VALUES ('2025-01-01', '2026-01-01');
```

## PERF-007: Use clustered columnstore for analytical fact tables

- **rule_id:** PERF-007
- **severity:** low
- **why it matters:** Applies only to data-warehouse fact tables that are mainly scanned and aggregated. Do not use on OLTP tables with frequent single-row updates.

Bad:

```sql
-- rowstore heap with 300 million rows used only for reporting
```

Good:

```sql
CREATE CLUSTERED COLUMNSTORE INDEX CCI_FactSales ON dw.FactSales;
```

## SEC-006: Use Always Encrypted for card numbers

- **rule_id:** SEC-006
- **severity:** high
- **why it matters:** Applies only to columns that store payment card numbers (PAN). Such columns must use Always Encrypted with deterministic encryption.

Bad:

```sql
CardNumber VARCHAR(19) NOT NULL
```

Good:

```sql
CardNumber VARCHAR(19) COLLATE Latin1_General_BIN2 ENCRYPTED WITH (...) NOT NULL
```
