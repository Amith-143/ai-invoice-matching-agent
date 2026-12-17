import type { GrnDetailDto } from "./receiver";

export interface VendorSummary {
  id: number;
  name: string;
  gstin: string;
  state_name: string;
  state_code: string;
  is_active: boolean;
  created_at: string;
}

export interface VendorListResponse {
  items: VendorSummary[];
  total: number;
}

export interface CreateVendorRequest {
  name: string;
  gstin: string;
  state_name: string;
  state_code: string;
}

export interface AdminPoLineCreateRequest {
  item_code?: string | null;
  item_name: string;
  hsn_code: string;
  qty_ordered: string;
  unit_price: string;
  gst_rate: string;
}

export interface AdminPoCreateRequest {
  po_number: string;
  vendor_id: number;
  po_date: string;
  expected_delivery_date?: string | null;
  bill_to_state_code: string;
  ship_to_state_code: string;
  assigned_receiver_id?: number | null;
  lines: AdminPoLineCreateRequest[];
}

export interface AdminAssignReceiverRequest {
  assigned_receiver_id: number | null;
}

export interface AdminPoLineDto {
  id: number;
  line_no: number;
  item_code: string | null;
  item_name: string;
  hsn_code: string;
  qty_ordered: string;
  unit_price: string;
  gst_rate: string;
  taxable_amount: string;
  gst_amount: string;
  line_total: string;
  prior_received_qty: string;
  prior_accepted_qty: string;
  prior_rejected_qty: string;
  remaining_qty: string;
}

export interface AdminPoSummary {
  id: number;
  po_number: string;
  vendor_id: number;
  supplier_name: string;
  supplier_gstin: string;
  po_date: string;
  expected_delivery_date: string | null;
  bill_to_state_code: string;
  ship_to_state_code: string;
  status: string;
  delivery_status: "pending" | "partially_received" | "completed" | string;
  assigned_receiver_id: number | null;
  assigned_receiver_username: string | null;
  assigned_receiver_full_name: string | null;
  line_count: number;
  ordered_items_summary: string;
  total_before_gst: string;
  total_gst_amount: string;
  total_po_value: string;
  total_ordered_qty: string;
  total_received_qty: string;
  total_accepted_qty: string;
  total_rejected_qty: string;
  total_remaining_qty: string;
  grn_count: number;
  created_at: string;
}

export interface AdminPoListResponse {
  items: AdminPoSummary[];
  total: number;
}

export interface AdminPoDetailResponse {
  po: AdminPoSummary;
  lines: AdminPoLineDto[];
  grns: GrnDetailDto[];
}
