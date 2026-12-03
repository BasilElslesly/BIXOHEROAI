# BIXOHEROAI POS Integration

This is a local, read-only MCP adapter for the existing POS API at http://127.0.0.1:8000.

Available tools:
- pos_health
- pos_inventory_overview
- pos_search_products
- pos_list_customers (IDs and names only; excludes phone, email, and address)
- pos_sales_overview
- pos_list_sales (IDs and totals only)

The adapter uses HTTP GET only. It does not create or modify products, customers, sales, stock quantities, or POS users. Write operations must be designed separately with owner approval and audit logging.
