import { PurchaseOrderManagementSection } from "./PurchaseOrderManagementSection";

export function AdminPurchaseOrdersPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-lg font-semibold tracking-tight text-ink">
          Purchase Orders &amp; Receiver Assignment
        </h1>
        <p className="text-xs text-ink-muted">
          Create Purchase Orders, register suppliers, assign Goods Receivers, and track
          delivery fulfillment.
        </p>
      </div>
      <PurchaseOrderManagementSection />
    </div>
  );
}
