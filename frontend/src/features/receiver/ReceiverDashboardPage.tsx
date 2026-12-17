import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  ClipboardList,
  Eye,
  PackageCheck,
  RefreshCw,
  Truck,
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
import { formatInvoiceDate } from "@/features/invoices/invoiceFormat";
import { extractValidationErrorMessage } from "@/features/auth/userValidation";
import { receiverApi } from "@/services/receiverApi";
import type { GrnDetailDto, ReceiverPoLineSummary } from "@/types/receiver";

interface LineDraft {
  qtyReceived: string;
  qtyAccepted: string;
  qtyRejected: string;
  remarks: string;
}

function todayIsoDate(): string {
  return new Date().toISOString().slice(0, 10);
}

function toScaled4(raw: string): number {
  const num = Number(raw);
  return Number.isFinite(num) ? Math.round(num * 10000) : NaN;
}

function poDeliveryBadge(deliveryStatus: string, remainingQty: string) {
  const rem = Number(remainingQty);
  if (deliveryStatus === "completed" || (Number.isFinite(rem) && rem <= 0)) {
    return <Badge tone="emerald">Completed</Badge>;
  }
  if (deliveryStatus === "partially_received") {
    return <Badge tone="amber">Partially Received</Badge>;
  }
  return <Badge tone="slate">Pending</Badge>;
}

function grnStatusBadge(status: string) {
  if (status === "Rejected") {
    return <Badge tone="crimson">Rejected</Badge>;
  }
  if (status === "Partial Reject") {
    return <Badge tone="amber">Partial Reject</Badge>;
  }
  return <Badge tone="emerald">{status || "Accepted"}</Badge>;
}

export function ReceiverDashboardPage() {
  const queryClient = useQueryClient();

  const assignedSectionRef = useRef<HTMLDivElement | null>(null);
  const grnFormSectionRef = useRef<HTMLDivElement | null>(null);
  const grnHistorySectionRef = useRef<HTMLDivElement | null>(null);
  const draftedPoKeyRef = useRef<string | null>(null);

  const [selectedPoId, setSelectedPoId] = useState<number | null>(null);
  const [inspectPoModalId, setInspectPoModalId] = useState<number | null>(null);
  const [receivedDate, setReceivedDate] = useState<string>(todayIsoDate());
  const [grnNumberInput, setGrnNumberInput] = useState<string>("");
  const [headerRemarks, setHeaderRemarks] = useState<string>("");
  const [lineDrafts, setLineDrafts] = useState<Record<number, LineDraft>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [inspectedGrn, setInspectedGrn] = useState<GrnDetailDto | null>(null);

  const posQuery = useQuery({
    queryKey: ["receiver", "purchase-orders"],
    queryFn: ({ signal }) => receiverApi.listPurchaseOrders(signal),
  });

  const grnsQuery = useQuery({
    queryKey: ["receiver", "grns"],
    queryFn: ({ signal }) => receiverApi.listGrns(signal),
  });

  const poDetailQuery = useQuery({
    queryKey: ["receiver", "purchase-order", selectedPoId],
    queryFn: ({ signal }) => receiverApi.getPurchaseOrderDetail(selectedPoId!, signal),
    enabled: selectedPoId !== null,
  });

  const inspectPoModalQuery = useQuery({
    queryKey: ["receiver", "purchase-order", inspectPoModalId],
    queryFn: ({ signal }) =>
      receiverApi.getPurchaseOrderDetail(inspectPoModalId!, signal),
    enabled: inspectPoModalId !== null,
  });

  useEffect(() => {
    const poData = poDetailQuery.data;
    const lines = poData?.lines ?? [];
    if (!poData || lines.length === 0) {
      draftedPoKeyRef.current = null;
      setLineDrafts({});
      return;
    }
    const nextKey = `${poData.po.id}:${poData.po.grn_count}`;
    if (draftedPoKeyRef.current === nextKey) {
      return;
    }
    draftedPoKeyRef.current = nextKey;
    const next: Record<number, LineDraft> = {};
    for (const line of lines) {
      next[line.id] = {
        qtyReceived: line.remaining_qty,
        qtyAccepted: line.remaining_qty,
        qtyRejected: "0",
        remarks: "",
      };
    }
    setLineDrafts(next);
    setFormError(null);
  }, [poDetailQuery.data]);

  const submitGrnMutation = useMutation({
    mutationFn: receiverApi.createGrn,
    onSuccess: (created) => {
      setSuccessMessage(
        `Submitted ${created.grn_number} for PO ${created.po_number} (${created.lines.length} line item(s)).`,
      );
      setFormError(null);
      setGrnNumberInput("");
      setHeaderRemarks("");
      void queryClient.invalidateQueries({ queryKey: ["receiver"] });
    },
    onError: (err) => {
      setSuccessMessage(null);
      setFormError(
        extractValidationErrorMessage(err, "Unable to submit Goods Received Note."),
      );
    },
  });

  const handleDraftChange = (
    poLineId: number,
    field: keyof LineDraft,
    value: string,
  ) => {
    setLineDrafts((prev) => ({
      ...prev,
      [poLineId]: {
        ...(prev[poLineId] ?? {
          qtyReceived: "0",
          qtyAccepted: "0",
          qtyRejected: "0",
          remarks: "",
        }),
        [field]: value,
      },
    }));
  };

  const handleOpenRecordGrn = (poId: number) => {
    setSelectedPoId(poId);
    setSuccessMessage(null);
    setFormError(null);
    setTimeout(() => {
      grnFormSectionRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    }, 50);
  };

  const handleSubmitGrn = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!poDetailQuery.data) return;

    setFormError(null);
    setSuccessMessage(null);

    if (!receivedDate) {
      setFormError("Delivery / Received date is required.");
      return;
    }

    const linesToSubmit = [];
    for (const line of poDetailQuery.data.lines) {
      const draft = lineDrafts[line.id];
      if (!draft) continue;

      const recText = draft.qtyReceived.trim() || "0";
      const accText = draft.qtyAccepted.trim() || "0";
      const rejText = draft.qtyRejected.trim() || "0";
      const rec = toScaled4(recText);
      const acc = toScaled4(accText);
      const rej = toScaled4(rejText);
      const rem = toScaled4(line.remaining_qty);

      if (Number.isNaN(rec) || Number.isNaN(acc) || Number.isNaN(rej)) {
        setFormError(`Enter valid numeric quantities for item "${line.item_name}".`);
        return;
      }
      if (rec < 0 || acc < 0 || rej < 0) {
        setFormError(`Quantities cannot be negative for item "${line.item_name}".`);
        return;
      }
      if (rec === 0) {
        if (acc !== 0 || rej !== 0) {
          setFormError(
            `Accepted and rejected quantities must be 0 when received quantity is 0 for "${line.item_name}".`,
          );
          return;
        }
        continue; // Omitted from partial delivery GRN
      }
      if (acc > rec) {
        setFormError(
          `Accepted quantity cannot exceed received quantity for "${line.item_name}".`,
        );
        return;
      }
      if (acc + rej !== rec) {
        setFormError(
          `Accepted + rejected quantity must equal received quantity for "${line.item_name}".`,
        );
        return;
      }
      if (rec > rem) {
        setFormError(
          `Received quantity (${recText}) exceeds remaining PO quantity (${line.remaining_qty}) for "${line.item_name}".`,
        );
        return;
      }

      linesToSubmit.push({
        po_line_id: line.id,
        qty_received: recText,
        qty_accepted: accText,
        qty_rejected: rejText,
        remarks: draft.remarks.trim() || null,
      });
    }

    if (linesToSubmit.length === 0) {
      setFormError("Enter a received quantity greater than 0 for at least one item.");
      return;
    }

    submitGrnMutation.mutate({
      po_id: poDetailQuery.data.po.id,
      grn_number: grnNumberInput.trim() || null,
      received_date: receivedDate,
      remarks: headerRemarks.trim() || null,
      lines: linesToSubmit,
    });
  };

  const pos = posQuery.data?.items ?? [];
  const grns = grnsQuery.data?.items ?? [];
  const pendingCount = pos.filter(
    (p) => p.delivery_status === "pending" && Number(p.total_remaining_qty) > 0,
  ).length;
  const partialCount = pos.filter(
    (p) => p.delivery_status === "partially_received" && Number(p.total_remaining_qty) > 0,
  ).length;
  const completedCount = pos.filter(
    (p) => p.delivery_status === "completed" || Number(p.total_remaining_qty) <= 0,
  ).length;

  const selectedPo = poDetailQuery.data?.po ?? null;
  const poFullyReceived =
    selectedPo !== null &&
    (selectedPo.delivery_status === "completed" ||
      Number(selectedPo.total_remaining_qty) <= 0);
  const poClosedForReceipt =
    selectedPo !== null &&
    (!["open", "partially_billed"].includes(selectedPo.status) || poFullyReceived);

  const firstOpenPo = pos.find(
    (p) =>
      ["open", "partially_billed"].includes(p.status) &&
      p.delivery_status !== "completed" &&
      Number(p.total_remaining_qty) > 0,
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-ink">
            Goods Receiver Dashboard
          </h1>
          <p className="text-xs text-ink-muted">
            Inspect assigned Purchase Orders, record accepted/rejected quantities, and
            submit Goods Received Notes (GRNs) for three-way invoice matching.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => {
              void queryClient.invalidateQueries({ queryKey: ["receiver"] });
            }}
            disabled={posQuery.isFetching || grnsQuery.isFetching}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${
                posQuery.isFetching || grnsQuery.isFetching ? "animate-spin" : ""
              }`}
              aria-hidden="true"
            />
            <span>Refresh Purchase Orders</span>
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() =>
              assignedSectionRef.current?.scrollIntoView?.({
                behavior: "smooth",
                block: "start",
              })
            }
          >
            <Truck className="h-3.5 w-3.5" aria-hidden="true" />
            <span>View Assigned Orders</span>
          </Button>
          <Button
            type="button"
            variant="primary"
            size="sm"
            disabled={!firstOpenPo}
            onClick={() => {
              if (firstOpenPo) {
                handleOpenRecordGrn(firstOpenPo.id);
              }
            }}
          >
            <ClipboardList className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Record Goods Received</span>
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() =>
              grnHistorySectionRef.current?.scrollIntoView?.({
                behavior: "smooth",
                block: "start",
              })
            }
          >
            <PackageCheck className="h-3.5 w-3.5" aria-hidden="true" />
            <span>View Submitted GRNs</span>
          </Button>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <Card>
          <CardContent className="pt-4">
            <p className="text-xs text-ink-muted">Assigned Purchase Orders</p>
            <p className="mt-1 text-2xl font-semibold text-ink">{pos.length}</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-4">
            <p className="text-xs text-ink-muted">Pending Deliveries</p>
            <p className="mt-1 text-2xl font-semibold text-amber">{pendingCount}</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-4">
            <p className="text-xs text-ink-muted">Partially Received Orders</p>
            <p className="mt-1 text-2xl font-semibold text-matched">{partialCount}</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-4">
            <p className="text-xs text-ink-muted">Completed Deliveries</p>
            <p className="mt-1 text-2xl font-semibold text-emerald">{completedCount}</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-4">
            <p className="text-xs text-ink-muted">Submitted GRNs</p>
            <p className="mt-1 text-2xl font-semibold text-emerald">{grns.length}</p>
          </CardContent>
        </Card>
      </div>

      {successMessage && (
        <AlertBanner variant="success" title="Goods Received Note recorded">
          {successMessage}
        </AlertBanner>
      )}

      <div ref={assignedSectionRef}>
        <Card>
          <CardHeader>
            <CardTitle>Assigned Purchase Orders</CardTitle>
          </CardHeader>
          <CardContent>
            {posQuery.isLoading ? (
              <LoadingIndicator label="Loading Purchase Orders..." />
            ) : posQuery.isError ? (
              <AlertBanner variant="error" title="Could not load Purchase Orders">
                {extractValidationErrorMessage(
                  posQuery.error,
                  "Failed to fetch assigned Purchase Orders.",
                )}
              </AlertBanner>
            ) : pos.length === 0 ? (
              <EmptyState
                icon={<Truck className="h-6 w-6" aria-hidden="true" />}
                title="No Purchase Orders assigned yet."
                description="Your assigned Purchase Orders will appear here once the purchasing team creates and assigns them."
              />
            ) : (
              <Table>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>PO Number</TableHeaderCell>
                    <TableHeaderCell>Supplier</TableHeaderCell>
                    <TableHeaderCell>PO Date</TableHeaderCell>
                    <TableHeaderCell>Expected Delivery Date</TableHeaderCell>
                    <TableHeaderCell>Ordered Items</TableHeaderCell>
                    <TableHeaderCell>Ordered Quantity</TableHeaderCell>
                    <TableHeaderCell>Received Quantity</TableHeaderCell>
                    <TableHeaderCell>Remaining Quantity</TableHeaderCell>
                    <TableHeaderCell>Status</TableHeaderCell>
                    <TableHeaderCell>Actions</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {pos.map((po) => {
                    const isSelected = po.id === selectedPoId;
                    const canReceive =
                      ["open", "partially_billed"].includes(po.status) &&
                      po.delivery_status !== "completed" &&
                      Number(po.total_remaining_qty) > 0;
                    return (
                      <TableRow
                        key={po.id}
                        className={isSelected ? "bg-surface-muted" : undefined}
                      >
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
                        <TableCell className="text-xs">{po.po_date}</TableCell>
                        <TableCell className="text-xs">
                          {po.expected_delivery_date ?? "—"}
                        </TableCell>
                        <TableCell className="text-xs">
                          {po.ordered_items_summary || `${po.line_count} item(s)`}
                        </TableCell>
                        <TableCell className="font-mono text-xs">
                          {po.total_ordered_qty}
                        </TableCell>
                        <TableCell className="font-mono text-xs">
                          <div>Acc: {po.total_accepted_qty}</div>
                          {Number(po.total_rejected_qty) > 0 && (
                            <div className="text-[11px] text-crimson">
                              Rej: {po.total_rejected_qty}
                            </div>
                          )}
                        </TableCell>
                        <TableCell className="font-mono text-xs font-semibold text-ink">
                          {po.total_remaining_qty}
                        </TableCell>
                        <TableCell>
                          {poDeliveryBadge(po.delivery_status, po.total_remaining_qty)}
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Button
                              type="button"
                              variant="secondary"
                              size="sm"
                              onClick={() => setInspectPoModalId(po.id)}
                            >
                              <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>View Details</span>
                            </Button>
                            <Button
                              type="button"
                              variant={isSelected ? "primary" : "secondary"}
                              size="sm"
                              disabled={!canReceive}
                              onClick={() => handleOpenRecordGrn(po.id)}
                            >
                              <ClipboardList className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>
                                {!canReceive
                                  ? "Completed"
                                  : isSelected
                                    ? "Recording..."
                                    : "Record Goods Received"}
                              </span>
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>

      {selectedPoId !== null && (
        <div ref={grnFormSectionRef}>
          <Card>
            <CardHeader>
              <CardTitle>
                Goods Receipt &amp; GRN Submission{" "}
                {selectedPo ? `— ${selectedPo.po_number}` : ""}
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {poDetailQuery.isLoading ? (
                <LoadingIndicator label="Loading PO delivery lines..." />
              ) : poDetailQuery.isError ? (
                <AlertBanner variant="error" title="Could not load PO details">
                  {extractValidationErrorMessage(
                    poDetailQuery.error,
                    "Failed to load PO line details.",
                  )}
                </AlertBanner>
              ) : poDetailQuery.data ? (
                <>
                  <div className="grid gap-3 rounded-md border border-border bg-surface-muted p-3 text-xs sm:grid-cols-4">
                    <div>
                      <span className="text-ink-muted">PO Number</span>
                      <p className="font-mono font-semibold text-ink">
                        {poDetailQuery.data.po.po_number}
                      </p>
                    </div>
                    <div>
                      <span className="text-ink-muted">Supplier</span>
                      <p className="font-semibold text-ink">
                        {poDetailQuery.data.po.supplier_name}
                      </p>
                    </div>
                    <div>
                      <span className="text-ink-muted">
                        Ordered / Previously Received
                      </span>
                      <p className="font-mono font-semibold text-ink">
                        {poDetailQuery.data.po.total_ordered_qty} /{" "}
                        {poDetailQuery.data.po.total_received_qty}
                      </p>
                    </div>
                    <div>
                      <span className="text-ink-muted">Remaining Total Qty</span>
                      <p className="font-mono font-semibold text-ink">
                        {poDetailQuery.data.po.total_remaining_qty}
                      </p>
                    </div>
                  </div>

                  {formError && (
                    <AlertBanner variant="error" title="GRN validation error">
                      {formError}
                    </AlertBanner>
                  )}

                  {poClosedForReceipt ? (
                    <AlertBanner
                      variant="warning"
                      title={
                        poFullyReceived
                          ? "PO fully received"
                          : "PO closed for receipt"
                      }
                    >
                      {poFullyReceived
                        ? `Purchase Order ${poDetailQuery.data.po.po_number} has zero remaining ordered quantity and cannot accept additional goods.`
                        : `This Purchase Order has status ${poDetailQuery.data.po.status} and cannot receive additional deliveries.`}
                    </AlertBanner>
                  ) : (
                    <form onSubmit={handleSubmitGrn} noValidate className="space-y-4">
                      <div className="grid gap-4 sm:grid-cols-3">
                        <div>
                          <Label htmlFor="grn-received-date" required>
                            Delivery Date
                          </Label>
                          <Input
                            id="grn-received-date"
                            type="date"
                            value={receivedDate}
                            disabled={submitGrnMutation.isPending}
                            onChange={(e) => setReceivedDate(e.target.value)}
                          />
                        </div>
                        <div>
                          <Label htmlFor="grn-number-input">
                            GRN / Delivery Reference (optional)
                          </Label>
                          <Input
                            id="grn-number-input"
                            type="text"
                            maxLength={40}
                            placeholder="Auto-generated if blank"
                            value={grnNumberInput}
                            disabled={submitGrnMutation.isPending}
                            onChange={(e) => setGrnNumberInput(e.target.value)}
                          />
                        </div>
                        <div>
                          <Label htmlFor="grn-header-remarks">Remarks</Label>
                          <Input
                            id="grn-header-remarks"
                            type="text"
                            placeholder="Dock, challan, or packaging notes"
                            value={headerRemarks}
                            disabled={submitGrnMutation.isPending}
                            onChange={(e) => setHeaderRemarks(e.target.value)}
                          />
                        </div>
                      </div>

                      <Table>
                        <TableHead>
                          <TableRow>
                            <TableHeaderCell>PO Item</TableHeaderCell>
                            <TableHeaderCell>
                              Ordered / Prev Rec / Rem
                            </TableHeaderCell>
                            <TableHeaderCell>Current Received Qty</TableHeaderCell>
                            <TableHeaderCell>Accepted Qty</TableHeaderCell>
                            <TableHeaderCell>Rejected / Damaged Qty</TableHeaderCell>
                            <TableHeaderCell>Line Remarks</TableHeaderCell>
                          </TableRow>
                        </TableHead>
                        <TableBody>
                          {poDetailQuery.data.lines.map(
                            (line: ReceiverPoLineSummary) => {
                              const draft = lineDrafts[line.id] ?? {
                                qtyReceived: "0",
                                qtyAccepted: "0",
                                qtyRejected: "0",
                                remarks: "",
                              };
                              return (
                                <TableRow key={line.id}>
                                  <TableCell>
                                    <div className="space-y-0.5">
                                      <p className="text-xs font-medium text-ink">
                                        {line.item_name}
                                      </p>
                                      <p className="font-mono text-[11px] text-ink-muted">
                                        {line.item_code ?? "No SKU"} • HSN{" "}
                                        {line.hsn_code}
                                      </p>
                                    </div>
                                  </TableCell>
                                  <TableCell className="font-mono text-xs">
                                    {line.qty_ordered} / {line.prior_received_qty} /{" "}
                                    <strong className="text-ink">
                                      {line.remaining_qty}
                                    </strong>
                                  </TableCell>
                                  <TableCell>
                                    <Input
                                      aria-label={`Received quantity for ${line.item_name}`}
                                      type="number"
                                      step="0.0001"
                                      min="0"
                                      monospace
                                      value={draft.qtyReceived}
                                      disabled={submitGrnMutation.isPending}
                                      onChange={(e) =>
                                        handleDraftChange(
                                          line.id,
                                          "qtyReceived",
                                          e.target.value,
                                        )
                                      }
                                    />
                                  </TableCell>
                                  <TableCell>
                                    <Input
                                      aria-label={`Accepted quantity for ${line.item_name}`}
                                      type="number"
                                      step="0.0001"
                                      min="0"
                                      monospace
                                      value={draft.qtyAccepted}
                                      disabled={submitGrnMutation.isPending}
                                      onChange={(e) =>
                                        handleDraftChange(
                                          line.id,
                                          "qtyAccepted",
                                          e.target.value,
                                        )
                                      }
                                    />
                                  </TableCell>
                                  <TableCell>
                                    <Input
                                      aria-label={`Rejected quantity for ${line.item_name}`}
                                      type="number"
                                      step="0.0001"
                                      min="0"
                                      monospace
                                      value={draft.qtyRejected}
                                      disabled={submitGrnMutation.isPending}
                                      onChange={(e) =>
                                        handleDraftChange(
                                          line.id,
                                          "qtyRejected",
                                          e.target.value,
                                        )
                                      }
                                    />
                                  </TableCell>
                                  <TableCell>
                                    <Input
                                      aria-label={`Line remarks for ${line.item_name}`}
                                      type="text"
                                      placeholder="Damage or short note"
                                      value={draft.remarks}
                                      disabled={submitGrnMutation.isPending}
                                      onChange={(e) =>
                                        handleDraftChange(
                                          line.id,
                                          "remarks",
                                          e.target.value,
                                        )
                                      }
                                    />
                                  </TableCell>
                                </TableRow>
                              );
                            },
                          )}
                        </TableBody>
                      </Table>

                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <p className="text-xs text-ink-muted">
                          Accepted + Rejected quantities must equal Current Received
                          quantity. Leave <code>Current Received Qty</code> as{" "}
                          <code>0</code> for items not included in a partial delivery.
                        </p>
                        <Button
                          type="submit"
                          variant="primary"
                          loading={submitGrnMutation.isPending}
                        >
                          <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                          <span>
                            {submitGrnMutation.isPending
                              ? "Submitting GRN..."
                              : "Submit Goods Received Note"}
                          </span>
                        </Button>
                      </div>
                    </form>
                  )}
                </>
              ) : null}
            </CardContent>
          </Card>
        </div>
      )}

      <div ref={grnHistorySectionRef}>
        <Card>
          <CardHeader>
            <CardTitle>Delivery History ({grns.length})</CardTitle>
          </CardHeader>
          <CardContent>
            {grnsQuery.isLoading ? (
              <LoadingIndicator label="Loading GRN history..." />
            ) : grnsQuery.isError ? (
              <AlertBanner variant="error" title="Could not load GRN history">
                {extractValidationErrorMessage(
                  grnsQuery.error,
                  "Failed to fetch submitted GRNs.",
                )}
              </AlertBanner>
            ) : grns.length === 0 ? (
              <EmptyState
                icon={<PackageCheck className="h-6 w-6" aria-hidden="true" />}
                title="No GRNs submitted yet"
                description="Submitted Goods Received Notes will appear here for tracking and audit verification."
              />
            ) : (
              <Table>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>GRN Number</TableHeaderCell>
                    <TableHeaderCell>PO Number</TableHeaderCell>
                    <TableHeaderCell>Supplier</TableHeaderCell>
                    <TableHeaderCell>Received Date</TableHeaderCell>
                    <TableHeaderCell>Accepted Quantity</TableHeaderCell>
                    <TableHeaderCell>Rejected Quantity</TableHeaderCell>
                    <TableHeaderCell>Status</TableHeaderCell>
                    <TableHeaderCell>View Details</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {grns.map((grn) => (
                    <TableRow key={grn.id}>
                      <TableCell className="font-mono text-xs font-semibold">
                        {grn.grn_number}
                      </TableCell>
                      <TableCell className="font-mono text-xs">{grn.po_number}</TableCell>
                      <TableCell className="text-xs">{grn.supplier_name}</TableCell>
                      <TableCell className="text-xs">{grn.received_date}</TableCell>
                      <TableCell className="font-mono text-xs text-emerald">
                        {grn.total_accepted_qty}
                      </TableCell>
                      <TableCell className="font-mono text-xs text-crimson">
                        {grn.total_rejected_qty}
                      </TableCell>
                      <TableCell>{grnStatusBadge(grn.status)}</TableCell>
                      <TableCell>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => setInspectedGrn(grn)}
                        >
                          <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>View Details</span>
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>

      <Modal
        open={inspectPoModalId !== null}
        onClose={() => setInspectPoModalId(null)}
        title={
          inspectPoModalQuery.data
            ? `PO ${inspectPoModalQuery.data.po.po_number} Details`
            : "Purchase Order Details"
        }
      >
        {inspectPoModalQuery.isLoading ? (
          <LoadingIndicator label="Loading PO line items..." />
        ) : inspectPoModalQuery.data ? (
          <div className="space-y-4 text-xs">
            <div className="grid gap-3 rounded-md border border-border bg-surface-muted p-3 sm:grid-cols-2">
              <div>
                <span className="text-ink-muted">Supplier</span>
                <p className="font-semibold text-ink">
                  {inspectPoModalQuery.data.po.supplier_name} (
                  {inspectPoModalQuery.data.po.supplier_gstin})
                </p>
              </div>
              <div>
                <span className="text-ink-muted">PO Date / Expected Delivery</span>
                <p className="font-semibold text-ink">
                  {inspectPoModalQuery.data.po.po_date} /{" "}
                  {inspectPoModalQuery.data.po.expected_delivery_date ?? "—"}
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
                </TableRow>
              </TableHead>
              <TableBody>
                {inspectPoModalQuery.data.lines.map((ln) => (
                  <TableRow key={ln.id}>
                    <TableCell>
                      <div className="font-medium">{ln.item_name}</div>
                      <div className="font-mono text-[11px] text-ink-muted">
                        {ln.item_code ?? "No SKU"}
                      </div>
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
                  </TableRow>
                ))}
              </TableBody>
            </Table>

            {Number(inspectPoModalQuery.data.po.total_remaining_qty) > 0 && (
              <div className="flex justify-end">
                <Button
                  type="button"
                  variant="primary"
                  size="sm"
                  onClick={() => {
                    const id = inspectPoModalQuery.data!.po.id;
                    setInspectPoModalId(null);
                    handleOpenRecordGrn(id);
                  }}
                >
                  <ClipboardList className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Record Goods Received</span>
                </Button>
              </div>
            )}
          </div>
        ) : null}
      </Modal>

      <Modal
        open={inspectedGrn !== null}
        onClose={() => setInspectedGrn(null)}
        title={inspectedGrn ? `GRN ${inspectedGrn.grn_number}` : "GRN Detail"}
      >
        {inspectedGrn && (
          <div className="space-y-4">
            <div className="grid gap-3 rounded-md border border-border bg-surface-muted p-3 text-xs sm:grid-cols-2">
              <div>
                <span className="text-ink-muted">Purchase Order</span>
                <p className="font-mono font-semibold text-ink">
                  {inspectedGrn.po_number}
                </p>
              </div>
              <div>
                <span className="text-ink-muted">Supplier</span>
                <p className="font-semibold text-ink">
                  {inspectedGrn.supplier_name} ({inspectedGrn.supplier_gstin})
                </p>
              </div>
              <div>
                <span className="text-ink-muted">Received Date</span>
                <p className="font-semibold text-ink">{inspectedGrn.received_date}</p>
              </div>
              <div>
                <span className="text-ink-muted">Recorded By / Timestamp</span>
                <p className="font-semibold text-ink">
                  {inspectedGrn.receiver_full_name ||
                    inspectedGrn.receiver_username ||
                    "System"}{" "}
                  • {formatInvoiceDate(inspectedGrn.created_at)}
                </p>
              </div>
              {inspectedGrn.remarks && (
                <div className="sm:col-span-2">
                  <span className="text-ink-muted">Delivery Remarks</span>
                  <p className="text-ink">{inspectedGrn.remarks}</p>
                </div>
              )}
            </div>

            <Table>
              <TableHead>
                <TableRow>
                  <TableHeaderCell>Item</TableHeaderCell>
                  <TableHeaderCell>Ordered</TableHeaderCell>
                  <TableHeaderCell>Received</TableHeaderCell>
                  <TableHeaderCell>Accepted</TableHeaderCell>
                  <TableHeaderCell>Rejected</TableHeaderCell>
                  <TableHeaderCell>Remarks</TableHeaderCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {inspectedGrn.lines.map((line) => (
                  <TableRow key={line.id}>
                    <TableCell className="text-xs font-medium">
                      {line.item_name}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {line.ordered_qty ?? "-"}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {line.qty_received}
                    </TableCell>
                    <TableCell className="font-mono text-xs text-emerald">
                      {line.qty_accepted}
                    </TableCell>
                    <TableCell className="font-mono text-xs text-crimson">
                      {line.qty_rejected}
                    </TableCell>
                    <TableCell className="text-xs text-ink-muted">
                      {line.remarks ?? "-"}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </Modal>
    </div>
  );
}
