// Power Query (M): what Get Data > Google BigQuery generates, written out so the
// connection is documented in the repo. You normally DON'T paste this; the GUI builds it.
// If you want to: Home > Transform data > New Source > Blank Query > Advanced Editor.
//
// 1) Create two parameters first (Home > Manage Parameters > New):
//      GcpProject  (Text)  e.g. my-insider-project
//      BqDataset   (Text)  insider_trading
// 2) One query per table; this is fct_insider_trades. Copy it and change the Name for
//    dim_company, dim_insider, dim_date, mart_monthly_flow, mart_cluster_events.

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
