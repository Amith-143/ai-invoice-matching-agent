import { type RouteObject } from "react-router-dom";
import { AdminAuditPage } from "@/features/audit/AdminAuditPage";
import { AdminUsersPage } from "@/features/admin/AdminUsersPage";
import { LoginPage } from "@/features/auth/LoginPage";
import { ProtectedRoute, RoleRoute } from "@/features/auth/ProtectedRoute";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { InvoiceQueuePage } from "@/features/invoices/InvoiceQueuePage";
import { NotFoundPage } from "@/features/shell/NotFoundPage";
import { UploadInvoicePage } from "@/features/upload/UploadInvoicePage";
import { InvoiceWorkbenchPage } from "@/features/workbench/InvoiceWorkbenchPage";
import { AppShell } from "@/layouts/AppShell";

export const appRoutes: RouteObject[] = [
  {
    path: "/login",
    element: <LoginPage />,
  },
  {
    path: "/",
    element: (
      <ProtectedRoute>
        <AppShell />
      </ProtectedRoute>
    ),
    children: [
      {
        index: true,
        element: <DashboardPage />,
      },
      {
        path: "invoices",
        element: <InvoiceQueuePage />,
      },
      {
        path: "invoices/upload",
        element: (
          <RoleRoute requiredRole="Uploader">
            <UploadInvoicePage />
          </RoleRoute>
        ),
      },
      {
        path: "invoices/:invoiceId",
        element: <InvoiceWorkbenchPage />,
      },
      {
        path: "audit",
        element: (
          <RoleRoute requiredRole="Admin">
            <AdminAuditPage />
          </RoleRoute>
        ),
      },
      {
        path: "admin/users",
        element: (
          <RoleRoute requiredRole="Admin">
            <AdminUsersPage />
          </RoleRoute>
        ),
      },
      {
        path: "*",
        element: <NotFoundPage />,
      },
    ],
  },
  {
    path: "/setup",
    element: <LoginPage />,
  },
];
