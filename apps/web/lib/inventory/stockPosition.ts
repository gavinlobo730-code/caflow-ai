/** Closing stock as at a date, as GET /api/inventory/stock-summary serves it (apps/api/domain/reporting/stock_position.py,
 *  the mock twin of public.stock_position_as_at, migration 363). One description of the payload, read by the Inventory
 *  screen's dated register and by the stock register in Reports. */
export interface StockPosition {
  as_of: string;
  items: {
    service_catalogue_id: string;
    name: string;
    unit: string | null;
    hsn_sac: string | null;
    qty_units: string;
    value_paise: number;
    avg_cost_paise: number;
    last_movement_date: string | null;
    movements: number;
  }[];
  total_value_paise: number;
  total_items: number;
}
