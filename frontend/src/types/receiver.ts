export interface ReceiverPoLineSummary {
  id: number;
  line_no: number;
  item_code: string | null;
  item_name: string;
  hsn_code: string;
  qty_ordered: string;
  prior_received_qty: string;
  prior_accepted_qty: string;
  prior_rejected_qty: string;
  remaining_qty: string;
  unit_price: string;
  gst_rate: string;
}

export interface ReceiverPoSummary {
  id: number;
  po_number: string;
  vendor_id: number;
  supplier_name: string;
  supplier_gstin: string;
  po_date: string;
  expected_delivery_date: string | null;
  status: string;
  delivery_status: string;
  assigned_receiver_id: number | null;
  line_count: number;
  ordered_items_summary: string;
  total_ordered_qty: string;
  total_received_qty: string;
  total_accepted_qty: string;
  total_rejected_qty: string;
  total_remaining_qty: string;
  grn_count: number;
}

export interface ReceiverPoListResponse {
  items: ReceiverPoSummary[];
  total: number;
}

export interface GrnLineDto {
  id: number;
  po_line_id: number | null;
  item_code: string | null;
  item_name: string;
  ordered_qty: string | null;
  qty_received: string;
  qty_accepted: string;
  qty_rejected: string;
  remarks: string | null;
}

export interface GrnDetailDto {
  id: number;
  grn_number: string;
  po_id: number;
  po_number: string;
  supplier_name: string;
  supplier_gstin: string;
  received_date: string;
  received_by: number | null;
  receiver_username: string | null;
  receiver_full_name: string | null;
  remarks: string | null;
  total_received_qty: string;
  total_accepted_qty: string;
  total_rejected_qty: string;
  status: string;
  created_at: string;
  lines: GrnLineDto[];
}

export interface GrnListResponse {
  items: GrnDetailDto[];
  total: number;
}

export interface ReceiverPoDetailResponse {
  po: ReceiverPoSummary;
  lines: ReceiverPoLineSummary[];
  grns: GrnDetailDto[];
}

export interface GrnLineCreateRequest {
  po_line_id: number;
  qty_received: string;
  qty_accepted: string;
  qty_rejected: string;
  remarks?: string | null;
}

export interface CreateGrnRequest {
  po_id: number;
  grn_number?: string | null;
  received_date: string;
  remarks?: string | null;
  lines: GrnLineCreateRequest[];
}
