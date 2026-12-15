import { Link } from "react-router-dom";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
} from "@/components/ui";
import { formatInr } from "@/lib/format";
import type { InvoiceListItem } from "@/types/invoice";
import {
  formatInvoiceDate,
  InvoiceStatusBadge,
} from "./invoiceFormat";

export function InvoiceTable({
  items,
  caption = "Invoices",
}: {
  items: InvoiceListItem[];
  caption?: string;
}) {
  return (
    <Table aria-label={caption}>
      <TableHead>
        <tr>
          <TableHeaderCell>ID</TableHeaderCell>
          <TableHeaderCell>Invoice No.</TableHeaderCell>
          <TableHeaderCell>Vendor</TableHeaderCell>
          <TableHeaderCell>PO Ref</TableHeaderCell>
          <TableHeaderCell>Invoice Date</TableHeaderCell>
          <TableHeaderCell align="right">Grand Total</TableHeaderCell>
          <TableHeaderCell>Status</TableHeaderCell>
          <TableHeaderCell>Created</TableHeaderCell>
          <TableHeaderCell align="right">Action</TableHeaderCell>
        </tr>
      </TableHead>
      <TableBody>
        {items.map((item) => {
          const invoiceNo =
            item.invoice_number_raw || item.normalized_invoice_number || "Pending";
          const vendorLabel =
            item.vendor_name ??
            (item.vendor_id !== null ? `Vendor #${item.vendor_id}` : "—");

          return (
            <TableRow key={item.id}>
              <TableCell monospace>#{item.id}</TableCell>
              <TableCell monospace>{invoiceNo}</TableCell>
              <TableCell>{vendorLabel}</TableCell>
              <TableCell monospace>{item.po_ref_raw || "—"}</TableCell>
              <TableCell>{formatInvoiceDate(item.invoice_date)}</TableCell>
              <TableCell align="right" monospace>
                {formatInr(item.grand_total)}
              </TableCell>
              <TableCell>
                <InvoiceStatusBadge status={item.status} />
              </TableCell>
              <TableCell className="text-ink-muted whitespace-nowrap">
                {formatInvoiceDate(item.created_at, true)}
              </TableCell>
              <TableCell align="right">
                <Link
                  to={`/invoices/${item.id}`}
                  className="font-medium text-matched hover:underline whitespace-nowrap"
                >
                  Open
                </Link>
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
