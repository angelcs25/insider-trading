// BigQuery connection for fct_insider_trades (parameters: GcpProject, BqDataset).
// The other tables use the same query with a different Name.

let
    Source  = GoogleBigQuery.Database([BillingProject = GcpProject]),
    Project = Source{[Name = GcpProject]}[Data],
    Dataset = Project{[Name = BqDataset, Kind = "Schema"]}[Data],
    Table   = Dataset{[Name = "fct_insider_trades", Kind = "Table"]}[Data],
    Typed   = Table.TransformColumnTypes(
        Table,
        {
            {"transaction_date", type date},
            {"filing_date", type date},
            {"value", Currency.Type},
            {"net_value", Currency.Type},
            {"price", Currency.Type}
        }
    )
in
    Typed
