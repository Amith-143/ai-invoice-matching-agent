import { useMemo, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  Building,
  CheckCircle2,
  Eye,
  FilePlus2,
  Plus,
  Trash2,
  UserCheck,
} from "lucide-react";
import {
  AlertBanner,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  Label,
  LoadingIndicator,
  Modal,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
} from "@/components/ui";
import { extractValidationErrorMessage } from "@/features/auth/userValidation";
import { formatInr } from "@/lib/format";
import { adminPoApi } from "@/services/adminPoApi";
import { authApi } from "@/services/authApi";
import type { AdminPoSummary } from "@/types/adminPo";

const STATE_OPTIONS = [
  { code: "01", name: "Jammu and Kashmir" },
  { code: "02", name: "Himachal Pradesh" },
  { code: "03", name: "Punjab" },
  { code: "04", name: "Chandigarh" },
  { code: "05", name: "Uttarakhand" },
  { code: "06", name: "Haryana" },
  { code: "07", name: "Delhi" },
  { code: "08", name: "Rajasthan" },
  { code: "09", name: "Uttar Pradesh" },
  { code: "10", name: "Bihar" },
  { code: "11", name: "Sikkim" },
  { code: "12", name: "Arunachal Pradesh" },
  { code: "13", name: "Nagaland" },
  { code: "14", name: "Manipur" },
  { code: "15", name: "Mizoram" },
  { code: "16", name: "Tripura" },
  { code: "17", name: "Meghalaya" },
  { code: "18", name: "Assam" },
  { code: "19", name: "West Bengal" },
  { code: "20", name: "Jharkhand" },
  { code: "21", name: "Odisha" },
  { code: "22", name: "Chhattisgarh" },
  { code: "23", name: "Madhya Pradesh" },
  { code: "24", name: "Gujarat" },
  { code: "25", name: "Daman and Diu" },
  { code: "26", name: "Dadra and Nagar Haveli and Daman and Diu" },
  { code: "27", name: "Maharashtra" },
  { code: "29", name: "Karnataka" },
  { code: "30", name: "Goa" },
  { code: "31", name: "Lakshadweep" },
  { code: "32", name: "Kerala" },
  { code: "33", name: "Tamil Nadu" },
  { code: "34", name: "Puducherry" },
  { code: "35", name: "Andaman and Nicobar Islands" },
  { code: "36", name: "Telangana" },
  { code: "37", name: "Andhra Pradesh" },
  { code: "38", name: "Ladakh" },
  { code: "97", name: "Other Territory" },
];

interface DraftPoLine {
  key: number;
  itemCode: string;
  itemName: string;
  hsnCode: string;
  qtyOrdered: string;
  unitPrice: string;
  gstRate: string;
}

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

function deliveryStatusBadge(status: string) {
  if (status === "completed") {
    return <Badge tone="emerald">Completed</Badge>;
  }
  if (status === "partially_received") {
    return <Badge tone="amber">Partially Received</Badge>;
  }
  return <Badge tone="slate">Pending Delivery</Badge>;
}

export function PurchaseOrderManagementSection() {
  const queryClient = useQueryClient();

  const [showVendorModal, setShowVendorModal] = useState(false);
  const [vendorName, setVendorName] = useState("");
  const [vendorGstin, setVendorGstin] = useState("");
  const [vendorStateCode, setVendorStateCode] = useState("27");
  const [vendorError, setVendorError] = useState<string | null>(null);

  const [poNumber, setPoNumber] = useState("");
  const [vendorId, setVendorId] = useState<string>("");
  const [poDate, setPoDate] = useState<string>(todayIso());
  const [expectedDeliveryDate, setExpectedDeliveryDate] = useState<string>("");
  const [billToStateCode, setBillToStateCode] = useState<string>("36");
  const [shipToStateCode, setShipToStateCode] = useState<string>("36");
  const [assignedReceiverId, setAssignedReceiverId] = useState<string>("");
  const [lines, setLines] = useState<DraftPoLine[]>([
    {
      key: 1,
      itemCode: "",
      itemName: "",
      hsnCode: "",
      qtyOrdered: "10",
      unitPrice: "100.00",
      gstRate: "18.00",
    },
  ]);

  const [poFormError, setPoFormError] = useState<string | null>(null);
  const [poSuccess, setPoSuccess] = useState<string | null>(null);
  const [rowAssignDrafts, setRowAssignDrafts] = useState<Record<number, string>>({});
  const [inspectedPoId, setInspectedPoId] = useState<number | null>(null);

  const vendorsQuery = useQuery({
    queryKey: ["admin", "vendors"],
    queryFn: ({ signal }) => adminPoApi.listVendors(signal),
  });

  const usersQuery = useQuery({
    queryKey: ["admin", "users"],
    queryFn: ({ signal }) => authApi.listAdminUsers(signal),
  });

  const posQuery = useQuery({
    queryKey: ["admin", "purchase-orders"],
    queryFn: ({ signal }) => adminPoApi.listPurchaseOrders(signal),
  });

  const poDetailQuery = useQuery({
    queryKey: ["admin", "purchase-order", inspectedPoId],
    queryFn: ({ signal }) => adminPoApi.getPurchaseOrderDetail(inspectedPoId!, signal),
    enabled: inspectedPoId !== null,
  });

  const activeReceivers = useMemo(
    () =>
      (usersQuery.data?.items ?? []).filter(
        (u) => u.is_active && u.roles.includes("Receiver"),
      ),
    [usersQuery.data],
  );

  const vendors = vendorsQuery.data?.items ?? [];
  const purchaseOrders = posQuery.data?.items ?? [];

  const createVendorMutation = useMutation({
    mutationFn: adminPoApi.createVendor,
    onSuccess: (created) => {
      setVendorName("");
      setVendorGstin("");
      setVendorError(null);
      setShowVendorModal(false);
      setVendorId(String(created.id));
      setPoSuccess(`Supplier "${created.name}" (${created.gstin}) added.`);
      void queryClient.invalidateQueries({ queryKey: ["admin", "vendors"] });
    },
    onError: (err) => {
      setVendorError(
        extractValidationErrorMessage(err, "Unable to create supplier record."),
      );
    },
  });

  const createPoMutation = useMutation({
    mutationFn: adminPoApi.createPurchaseOrder,
    onSuccess: (created) => {
      setPoNumber("");
      setExpectedDeliveryDate("");
      setAssignedReceiverId("");
      setLines([
        {
          key: Date.now(),
          itemCode: "",
          itemName: "",
          hsnCode: "",
          qtyOrdered: "10",
          unitPrice: "100.00",
          gstRate: "18.00",
        },
      ]);
      setPoFormError(null);
      const receiverTxt = created.po.assigned_receiver_username
        ? ` and assigned to Receiver "${created.po.assigned_receiver_username}"`
        : " (unassigned)";
      setPoSuccess(
        `Purchase Order "${created.po.po_number}" saved${receiverTxt}.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["admin"] });
    },
    onError: (err) => {
      setPoSuccess(null);
      setPoFormError(
        extractValidationErrorMessage(err, "Unable to create Purchase Order."),
      );
    },
  });

  const assignMutation = useMutation({
    mutationFn: ({
      poId,
      receiverId,
    }: {
      poId: number;
      receiverId: number | null;
    }) => adminPoApi.assignReceiver(poId, { assigned_receiver_id: receiverId }),
    onSuccess: (updated) => {
      setPoFormError(null);
      setPoSuccess(
        updated.po.assigned_receiver_username
          ? `Assigned PO ${updated.po.po_number} to Receiver "${updated.po.assigned_receiver_username}".`
          : `Cleared Receiver assignment on PO ${updated.po.po_number}.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["admin"] });
    },
    onError: (err) => {
      setPoSuccess(null);
      setPoFormError(
        extractValidationErrorMessage(err, "Unable to update Receiver assignment."),
      );
    },
  });

  const draftSummary = useMemo(() => {
    let taxable = 0;
    let gst = 0;
    for (const ln of lines) {
      const q = Number(ln.qtyOrdered);
      const p = Number(ln.unitPrice);
      const g = Number(ln.gstRate);
      if (Number.isFinite(q) && Number.isFinite(p) && q > 0 && p >= 0) {
        const lineTaxable = q * p;
        taxable += lineTaxable;
        if (Number.isFinite(g) && g >= 0) {
          gst += lineTaxable * (g / 100);
        }
      }
    }
    return {
      taxable: taxable.toFixed(2),
      gst: gst.toFixed(2),
      total: (taxable + gst).toFixed(2),
    };
  }, [lines]);

  const handleVendorSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setVendorError(null);
    const cleanedName = vendorName.trim();
    const cleanedGstin = vendorGstin.trim().toUpperCase();
    const st = STATE_OPTIONS.find((s) => s.code === vendorStateCode);
    if (cleanedName.length < 2) {
      setVendorError("Supplier name must be at least 2 characters.");
      return;
    }
    if (cleanedGstin.length !== 15) {
      setVendorError("GSTIN must be 15 characters (e.g. 27AABCK1234L1Z9).");
      return;
    }
    createVendorMutation.mutate({
      name: cleanedName,
      gstin: cleanedGstin,
      state_name: st?.name ?? "India",
      state_code: vendorStateCode,
    });
  };

  const handleCreatePo = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setPoFormError(null);
    setPoSuccess(null);

    if (!poNumber.trim()) {
      setPoFormError("PO Number is required.");
      return;
    }
    if (!vendorId) {
      setPoFormError("Select a supplier before saving the Purchase Order.");
      return;
    }
    if (!poDate) {
      setPoFormError("PO Date is required.");
      return;
    }

    const formattedLines = [];
    for (const ln of lines) {
      if (!ln.itemName.trim()) {
        setPoFormError("Every PO line item requires a description.");
        return;
      }
      if (!/^[0-9]{4,8}$/.test(ln.hsnCode.trim())) {
        setPoFormError(
          `HSN/SAC code for "${ln.itemName.trim()}" must be 4 to 8 numeric digits.`,
        );
        return;
      }
      const qtyRaw = ln.qtyOrdered.trim();
      const priceRaw = ln.unitPrice.trim();
      const gstRaw = ln.gstRate.trim();
      const qtyNum = qtyRaw ? Number(qtyRaw) : NaN;
      const priceNum = priceRaw ? Number(priceRaw) : NaN;
      const gstNum = gstRaw ? Number(gstRaw) : NaN;
      if (!Number.isFinite(qtyNum) || qtyNum <= 0) {
        setPoFormError(`Ordered quantity for "${ln.itemName.trim()}" must be > 0.`);
        return;
      }
      if (!Number.isFinite(priceNum) || priceNum < 0) {
        setPoFormError(`Unit price for "${ln.itemName.trim()}" must be >= 0.`);
        return;
      }
      if (!Number.isFinite(gstNum) || gstNum < 0 || gstNum > 100) {
        setPoFormError(`GST rate for "${ln.itemName.trim()}" must be between 0 and 100.`);
        return;
      }
      formattedLines.push({
        item_code: ln.itemCode.trim() || null,
        item_name: ln.itemName.trim(),
        hsn_code: ln.hsnCode.trim(),
        qty_ordered: ln.qtyOrdered.trim(),
        unit_price: ln.unitPrice.trim(),
        gst_rate: ln.gstRate.trim(),
      });
    }

    createPoMutation.mutate({
      po_number: poNumber.trim(),
      vendor_id: Number(vendorId),
      po_date: poDate,
      expected_delivery_date: expectedDeliveryDate || null,
      bill_to_state_code: billToStateCode,
      ship_to_state_code: shipToStateCode,
      assigned_receiver_id: assignedReceiverId ? Number(assignedReceiverId) : null,
      lines: formattedLines,
    });
  };

  const handleAssignFromRow = (po: AdminPoSummary) => {
    const raw =
      rowAssignDrafts[po.id] !== undefined
        ? rowAssignDrafts[po.id]
        : po.assigned_receiver_id !== null
          ? String(po.assigned_receiver_id)
          : "";
    assignMutation.mutate({
      poId: po.id,
      receiverId: raw ? Number(raw) : null,
    });
  };

  return (
    <section aria-labelledby="admin-po-management" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="admin-po-management" className="text-sm font-semibold text-ink">
            Purchase Order Management &amp; Receiver Assignment
          </h2>
          <p className="text-xs text-ink-muted">
            Create verified Purchase Orders, add item lines, and assign active Goods
            Receivers so deliveries can be recorded.
          </p>
        </div>

        <Button
          type="button"
          variant="secondary"
          size="sm"
          onClick={() => {
            setVendorError(null);
            setShowVendorModal(true);
          }}
        >
          <Building className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Add Supplier</span>
        </Button>
      </div>

      {poSuccess && (
        <AlertBanner variant="success" title="Purchase Order updated">
          {poSuccess}
        </AlertBanner>
      )}
      {poFormError && (
        <AlertBanner variant="error" title="Purchase Order action failed">
          {poFormError}
        </AlertBanner>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Create Purchase Order</CardTitle>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleCreatePo} noValidate className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <div>
                <Label htmlFor="po-number-input" required>
                  PO Number
                </Label>
                <Input
                  id="po-number-input"
                  type="text"
                  placeholder="e.g. PO-2026-1001"
                  value={poNumber}
                  disabled={createPoMutation.isPending}
                  onChange={(e) => setPoNumber(e.target.value)}
                />
              </div>

              <div>
                <Label htmlFor="po-supplier-select" required>
                  Supplier
                </Label>
                <select
                  id="po-supplier-select"
                  className="h-9 w-full rounded-md border border-border bg-surface px-2.5 text-xs text-ink focus:border-slate-900 focus:outline-none"
                  value={vendorId}
                  disabled={createPoMutation.isPending || vendorsQuery.isLoading}
                  onChange={(e) => {
                    setVendorId(e.target.value);
                    const picked = vendors.find((v) => String(v.id) === e.target.value);
                    if (picked) {
                      setBillToStateCode("36");
                      setShipToStateCode("36");
                    }
                  }}
                >
                  <option value="">
                    {vendors.length === 0
                      ? "No suppliers yet — click Add Supplier"
                      : "Select a verified supplier..."}
                  </option>
                  {vendors
                    .filter((v) => v.is_active)
                    .map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.name} ({v.gstin})
                      </option>
                    ))}
                </select>
              </div>

              <div>
                <Label htmlFor="po-receiver-select">Assign Receiver</Label>
                <select
                  id="po-receiver-select"
                  className="h-9 w-full rounded-md border border-border bg-surface px-2.5 text-xs text-ink focus:border-slate-900 focus:outline-none"
                  value={assignedReceiverId}
                  disabled={createPoMutation.isPending}
                  onChange={(e) => setAssignedReceiverId(e.target.value)}
                >
                  <option value="">Unassigned (visible to active Receivers)</option>
                  {activeReceivers.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.full_name || r.username} ({r.username})
                    </option>
                  ))}
                </select>
                {activeReceivers.length === 0 && (
                  <p className="mt-1 text-[11px] text-amber">
                    No active Receiver accounts yet.{" "}
                    <Link to="/admin/users" className="underline">
                      Provision a Receiver
                    </Link>{" "}
                    or have one sign up via the Receiver portal.
                  </p>
                )}
              </div>

              <div>
                <Label htmlFor="po-date-input" required>
                  PO Date
                </Label>
                <Input
                  id="po-date-input"
                  type="date"
                  value={poDate}
                  disabled={createPoMutation.isPending}
                  onChange={(e) => setPoDate(e.target.value)}
                />
              </div>

              <div>
                <Label htmlFor="po-expected-delivery-input">
                  Expected Delivery Date
                </Label>
                <Input
                  id="po-expected-delivery-input"
                  type="date"
                  value={expectedDeliveryDate}
                  disabled={createPoMutation.isPending}
                  onChange={(e) => setExpectedDeliveryDate(e.target.value)}
                />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <Label htmlFor="po-bill-state">Bill-To State</Label>
                  <select
                    id="po-bill-state"
                    className="h-9 w-full rounded-md border border-border bg-surface px-2 text-xs text-ink"
                    value={billToStateCode}
                    onChange={(e) => setBillToStateCode(e.target.value)}
                  >
                    {STATE_OPTIONS.map((st) => (
                      <option key={st.code} value={st.code}>
                        {st.code} - {st.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <Label htmlFor="po-ship-state">Ship-To State</Label>
                  <select
                    id="po-ship-state"
                    className="h-9 w-full rounded-md border border-border bg-surface px-2 text-xs text-ink"
                    value={shipToStateCode}
                    onChange={(e) => setShipToStateCode(e.target.value)}
                  >
                    {STATE_OPTIONS.map((st) => (
                      <option key={st.code} value={st.code}>
                        {st.code} - {st.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-ink">
                  Purchase Order Line Items
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  onClick={() =>
                    setLines((prev) => [
                      ...prev,
                      {
                        key: Date.now() + prev.length,
                        itemCode: "",
                        itemName: "",
                        hsnCode: "",
                        qtyOrdered: "1",
                        unitPrice: "0.00",
                        gstRate: "18.00",
                      },
                    ])
                  }
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Add Line Item</span>
                </Button>
              </div>

              <Table>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>SKU / Code</TableHeaderCell>
                    <TableHeaderCell>Item Description *</TableHeaderCell>
                    <TableHeaderCell>HSN/SAC *</TableHeaderCell>
                    <TableHeaderCell>Ordered Qty *</TableHeaderCell>
                    <TableHeaderCell>Unit Price (INR) *</TableHeaderCell>
                    <TableHeaderCell>GST % *</TableHeaderCell>
                    <TableHeaderCell>Remove</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {lines.map((ln, idx) => (
                    <TableRow key={ln.key}>
                      <TableCell>
                        <Input
                          aria-label={`Line ${idx + 1} SKU`}
                          type="text"
                          placeholder="Optional"
                          monospace
                          value={ln.itemCode}
                          onChange={(e) =>
                            setLines((prev) =>
                              prev.map((row) =>
                                row.key === ln.key
                                  ? { ...row, itemCode: e.target.value }
                                  : row,
                              ),
                            )
                          }
                        />
                      </TableCell>
                      <TableCell>
                        <Input
                          aria-label={`Line ${idx + 1} Item Description`}
                          type="text"
                          placeholder="e.g. Steel Storage Rack"
                          value={ln.itemName}
                          onChange={(e) =>
                            setLines((prev) =>
                              prev.map((row) =>
                                row.key === ln.key
                                  ? { ...row, itemName: e.target.value }
                                  : row,
                              ),
                            )
                          }
                        />
                      </TableCell>
                      <TableCell>
                        <Input
                          aria-label={`Line ${idx + 1} HSN Code`}
                          type="text"
                          placeholder="7326"
                          monospace
                          value={ln.hsnCode}
                          onChange={(e) =>
                            setLines((prev) =>
                              prev.map((row) =>
                                row.key === ln.key
                                  ? { ...row, hsnCode: e.target.value }
                                  : row,
                              ),
                            )
                          }
                        />
                      </TableCell>
                      <TableCell>
                        <Input
                          aria-label={`Line ${idx + 1} Ordered Qty`}
                          type="number"
                          step="0.0001"
                          min="0.0001"
                          monospace
                          value={ln.qtyOrdered}
                          onChange={(e) =>
                            setLines((prev) =>
                              prev.map((row) =>
                                row.key === ln.key
                                  ? { ...row, qtyOrdered: e.target.value }
                                  : row,
                              ),
                            )
                          }
                        />
                      </TableCell>
                      <TableCell>
                        <Input
                          aria-label={`Line ${idx + 1} Unit Price`}
                          type="number"
                          step="0.01"
                          min="0"
                          monospace
                          value={ln.unitPrice}
                          onChange={(e) =>
                            setLines((prev) =>
                              prev.map((row) =>
                                row.key === ln.key
                                  ? { ...row, unitPrice: e.target.value }
                                  : row,
                              ),
                            )
                          }
                        />
                      </TableCell>
                      <TableCell>
                        <Input
                          aria-label={`Line ${idx + 1} GST Rate`}
                          type="number"
                          step="0.01"
                          min="0"
                          max="100"
                          monospace
                          value={ln.gstRate}
                          onChange={(e) =>
                            setLines((prev) =>
                              prev.map((row) =>
                                row.key === ln.key
                                  ? { ...row, gstRate: e.target.value }
                                  : row,
                              ),
                            )
                          }
                        />
                      </TableCell>
                      <TableCell>
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          disabled={lines.length <= 1}
                          aria-label={`Remove line ${idx + 1}`}
                          onClick={() =>
                            setLines((prev) =>
                              prev.filter((row) => row.key !== ln.key),
                            )
                          }
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-surface-muted px-3.5 py-2.5 text-xs">
              <div className="flex flex-wrap gap-4 font-mono">
                <span>
                  Taxable: <strong>{formatInr(draftSummary.taxable)}</strong>
                </span>
                <span>
                  Est. GST: <strong>{formatInr(draftSummary.gst)}</strong>
                </span>
                <span>
                  Total PO Value: <strong>{formatInr(draftSummary.total)}</strong>
                </span>
              </div>

              <Button
                type="submit"
                variant="primary"
                loading={createPoMutation.isPending}
              >
                <FilePlus2 className="h-4 w-4" aria-hidden="true" />
                <span>
                  {createPoMutation.isPending
                    ? "Saving Purchase Order..."
                    : "Save Purchase Order"}
                </span>
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Purchase Orders ({purchaseOrders.length})</CardTitle>
        </CardHeader>
        <CardContent>
          {posQuery.isLoading ? (
            <LoadingIndicator label="Loading Purchase Orders..." />
          ) : purchaseOrders.length === 0 ? (
            <EmptyState
              icon={<FilePlus2 className="h-6 w-6" aria-hidden="true" />}
              title="No Purchase Orders created yet"
              description="Add a verified supplier above and save your first Purchase Order to assign it to a Goods Receiver."
            />
          ) : (
            <Table>
              <TableHead>
                <TableRow>
                  <TableHeaderCell>PO Number</TableHeaderCell>
                  <TableHeaderCell>Supplier</TableHeaderCell>
                  <TableHeaderCell>Dates</TableHeaderCell>
                  <TableHeaderCell>Items / Total</TableHeaderCell>
                  <TableHeaderCell>Delivery Status</TableHeaderCell>
                  <TableHeaderCell>Assigned Receiver</TableHeaderCell>
                  <TableHeaderCell>Details</TableHeaderCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {purchaseOrders.map((po) => {
                  const selectedValue =
                    rowAssignDrafts[po.id] !== undefined
                      ? rowAssignDrafts[po.id]
                      : po.assigned_receiver_id !== null
                        ? String(po.assigned_receiver_id)
                        : "";
                  return (
                    <TableRow key={po.id}>
                      <TableCell className="font-mono text-xs font-semibold">
                        {po.po_number}
                      </TableCell>
                      <TableCell>
                        <div className="space-y-0.5">
                          <p className="text-xs font-medium text-ink">
                            {po.supplier_name}
                          </p>
                          <p className="font-mono text-[11px] text-ink-muted">
                            {po.supplier_gstin}
                          </p>
                        </div>
                      </TableCell>
                      <TableCell className="text-xs">
                        <div>PO: {po.po_date}</div>
                        <div className="text-[11px] text-ink-muted">
                          ETA: {po.expected_delivery_date ?? "—"}
                        </div>
                      </TableCell>
                      <TableCell className="text-xs">
                        <div>{po.ordered_items_summary}</div>
                        <div className="font-mono text-[11px] text-ink-muted">
                          {formatInr(po.total_po_value)} • Accepted {po.total_accepted_qty}/
                          {po.total_ordered_qty}
                        </div>
                      </TableCell>
                      <TableCell>
                        <div className="space-y-1">
                          {deliveryStatusBadge(po.delivery_status)}
                          <div className="text-[11px] text-ink-muted">
                            GRNs: {po.grn_count} • PO: {po.status}
                          </div>
                        </div>
                      </TableCell>
                      <TableCell>
                        <div className="flex items-center gap-1.5">
                          <select
                            aria-label={`Assign receiver for ${po.po_number}`}
                            className="h-8 rounded-md border border-border bg-surface px-2 text-xs text-ink"
                            value={selectedValue}
                            onChange={(e) =>
                              setRowAssignDrafts((prev) => ({
                                ...prev,
                                [po.id]: e.target.value,
                              }))
                            }
                          >
                            <option value="">Unassigned</option>
                            {activeReceivers.map((r) => (
                              <option key={r.id} value={r.id}>
                                {r.full_name || r.username} ({r.username})
                              </option>
                            ))}
                          </select>
                          <Button
                            type="button"
                            size="sm"
                            variant="secondary"
                            disabled={assignMutation.isPending}
                            onClick={() => handleAssignFromRow(po)}
                          >
                            <UserCheck className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Assign</span>
                          </Button>
                        </div>
                      </TableCell>
                      <TableCell>
                        <Button
                          type="button"
                          size="sm"
                          variant="secondary"
                          onClick={() => setInspectedPoId(po.id)}
                        >
                          <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>View</span>
                        </Button>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Modal
        open={showVendorModal}
        onClose={() => setShowVendorModal(false)}
        title="Add Verified Supplier"
      >
        <form onSubmit={handleVendorSubmit} noValidate className="space-y-4">
          {vendorError && (
            <AlertBanner variant="error" title="Supplier validation error">
              {vendorError}
            </AlertBanner>
          )}
          <div>
            <Label htmlFor="vendor-name-input" required>
              Supplier Name
            </Label>
            <Input
              id="vendor-name-input"
              type="text"
              placeholder="e.g. Konkan Steel Supplies"
              value={vendorName}
              onChange={(e) => setVendorName(e.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="vendor-gstin-input" required>
              Supplier GSTIN (15 characters)
            </Label>
            <Input
              id="vendor-gstin-input"
              type="text"
              placeholder="e.g. 27AABCK1234L1Z9"
              monospace
              maxLength={15}
              value={vendorGstin}
              onChange={(e) => {
                const next = e.target.value.toUpperCase();
                setVendorGstin(next);
                if (next.length >= 2 && STATE_OPTIONS.some((s) => s.code === next.slice(0, 2))) {
                  setVendorStateCode(next.slice(0, 2));
                }
              }}
            />
          </div>
          <div>
            <Label htmlFor="vendor-state-select" required>
              Supplier State
            </Label>
            <select
              id="vendor-state-select"
              className="h-9 w-full rounded-md border border-border bg-surface px-2.5 text-xs text-ink"
              value={vendorStateCode}
              onChange={(e) => setVendorStateCode(e.target.value)}
            >
              {STATE_OPTIONS.map((st) => (
                <option key={st.code} value={st.code}>
                  {st.code} - {st.name}
                </option>
              ))}
            </select>
          </div>
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setShowVendorModal(false)}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              loading={createVendorMutation.isPending}
            >
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              <span>Save Supplier</span>
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={inspectedPoId !== null}
        onClose={() => setInspectedPoId(null)}
        title={
          poDetailQuery.data
            ? `Purchase Order ${poDetailQuery.data.po.po_number}`
            : "Purchase Order Details"
        }
      >
        {poDetailQuery.isLoading ? (
          <LoadingIndicator label="Loading PO details..." />
        ) : poDetailQuery.data ? (
          <div className="space-y-4 text-xs">
            <div className="grid gap-3 rounded-md border border-border bg-surface-muted p-3 sm:grid-cols-2">
              <div>
                <span className="text-ink-muted">Supplier</span>
                <p className="font-semibold text-ink">
                  {poDetailQuery.data.po.supplier_name} (
                  {poDetailQuery.data.po.supplier_gstin})
                </p>
              </div>
              <div>
                <span className="text-ink-muted">Assigned Receiver</span>
                <p className="font-semibold text-ink">
                  {poDetailQuery.data.po.assigned_receiver_full_name ||
                    poDetailQuery.data.po.assigned_receiver_username ||
                    "Unassigned"}
                </p>
              </div>
              <div>
                <span className="text-ink-muted">PO Date / Expected Delivery</span>
                <p className="font-semibold text-ink">
                  {poDetailQuery.data.po.po_date} /{" "}
                  {poDetailQuery.data.po.expected_delivery_date ?? "Not specified"}
                </p>
              </div>
              <div>
                <span className="text-ink-muted">Total PO Value</span>
                <p className="font-mono font-semibold text-ink">
                  {formatInr(poDetailQuery.data.po.total_po_value)} (Before GST:{" "}
                  {formatInr(poDetailQuery.data.po.total_before_gst)})
                </p>
              </div>
            </div>

            <Table>
              <TableHead>
                <TableRow>
                  <TableHeaderCell>Item</TableHeaderCell>
                  <TableHeaderCell>HSN</TableHeaderCell>
                  <TableHeaderCell>Ordered</TableHeaderCell>
                  <TableHeaderCell>Accepted</TableHeaderCell>
                  <TableHeaderCell>Rejected</TableHeaderCell>
                  <TableHeaderCell>Remaining</TableHeaderCell>
                  <TableHeaderCell>Line Total</TableHeaderCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {poDetailQuery.data.lines.map((ln) => (
                  <TableRow key={ln.id}>
                    <TableCell>
                      <div className="font-medium">{ln.item_name}</div>
                      {ln.item_code && (
                        <div className="font-mono text-[11px] text-ink-muted">
                          {ln.item_code}
                        </div>
                      )}
                    </TableCell>
                    <TableCell className="font-mono">{ln.hsn_code}</TableCell>
                    <TableCell className="font-mono">{ln.qty_ordered}</TableCell>
                    <TableCell className="font-mono text-emerald">
                      {ln.prior_accepted_qty}
                    </TableCell>
                    <TableCell className="font-mono text-crimson">
                      {ln.prior_rejected_qty}
                    </TableCell>
                    <TableCell className="font-mono font-semibold">
                      {ln.remaining_qty}
                    </TableCell>
                    <TableCell className="font-mono">
                      {formatInr(ln.line_total)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>

            <div className="space-y-1">
              <p className="font-semibold text-ink">
                Submitted GRNs ({poDetailQuery.data.grns.length})
              </p>
              {poDetailQuery.data.grns.length === 0 ? (
                <p className="text-ink-muted">No GRNs submitted yet for this PO.</p>
              ) : (
                <ul className="space-y-1">
                  {poDetailQuery.data.grns.map((g) => (
                    <li
                      key={g.id}
                      className="flex items-center justify-between rounded border border-border px-2.5 py-1.5"
                    >
                      <span className="font-mono font-semibold">{g.grn_number}</span>
                      <span>
                        Received {g.received_date} • Accepted {g.total_accepted_qty} /
                        Rejected {g.total_rejected_qty}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        ) : null}
      </Modal>
    </section>
  );
}
