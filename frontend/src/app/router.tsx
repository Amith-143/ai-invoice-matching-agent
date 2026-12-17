import { Navigate, type RouteObject } from "react-router-dom";
import { AdminDashboardPage } from "@/features/admin/AdminDashboardPage";
import { AdminPurchaseOrdersPage } from "@/features/admin/AdminPurchaseOrdersPage";
import { AdminUsersPage } from "@/features/admin/AdminUsersPage";
import { AdminAuditPage } from "@/features/audit/AdminAuditPage";
import { AdminSetupPage } from "@/features/auth/AdminSetupPage";
import { resolveDefaultDashboardPath, useAuth } from "@/features/auth/AuthContext";
import { LoginPage } from "@/features/auth/LoginPage";
import { PortalAuthPage } from "@/features/auth/PortalAuthPage";
import { ProtectedRoute, RoleRoute } from "@/features/auth/ProtectedRoute";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { InvoiceQueuePage } from "@/features/invoices/InvoiceQueuePage";
import { LandingPage } from "@/features/landing/LandingPage";
import { ReceiverDashboardPage } from "@/features/receiver/ReceiverDashboardPage";
import { NotFoundPage } from "@/features/shell/NotFoundPage";
import { UploadInvoicePage } from "@/features/upload/UploadInvoicePage";
import { UploaderDashboardPage } from "@/features/uploader/UploaderDashboardPage";
import { InvoiceWorkbenchPage } from "@/features/workbench/InvoiceWorkbenchPage";
import { AppShell } from "@/layouts/AppShell";

function RoleDashboardRedirect() {
  const { user } = useAuth();
  const target = user ? resolveDefaultDashboardPath(user.roles) : "/";
  return <Navigate to={target} replace />;
}

export const appRoutes: RouteObject[] = [
  {
    path: "/login",
    element: <LoginPage />,
  },
  {
    path: "/",
    element: <LandingPage />,
  },
  {
    path: "/uploader/auth",
    element: <PortalAuthPage portal="uploader" />,
  },
  {
    path: "/receiver/auth",
    element: <PortalAuthPage portal="receiver" />,
  },
  {
    path: "/reviewer/login",
    element: <PortalAuthPage portal="reviewer" />,
  },
  {
    path: "/admin/login",
    element: <PortalAuthPage portal="admin" />,
  },
  {
    path: "/admin/setup",
    element: <AdminSetupPage />,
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
        path: "dashboard",
        element: <RoleDashboardRedirect />,
      },
      {
        path: "uploader/dashboard",
        element: (
          <RoleRoute requiredRole="Uploader">
            <UploaderDashboardPage />
          </RoleRoute>
        ),
      },
      {
        path: "receiver/dashboard",
        element: (
          <RoleRoute requiredRole="Receiver">
            <ReceiverDashboardPage />
          </RoleRoute>
        ),
      },
      {
        path: "reviewer/dashboard",
        element: (
          <RoleRoute requiredRole="Reviewer">
            <DashboardPage />
          </RoleRoute>
        ),
      },
      {
        path: "admin/dashboard",
        element: (
          <RoleRoute requiredRole="Admin">
            <AdminDashboardPage />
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
        path: "admin/purchase-orders",
        element: (
          <RoleRoute requiredRole="Admin">
            <AdminPurchaseOrdersPage />
          </RoleRoute>
        ),
      },
      {
        path: "admin/audit",
        element: (
          <RoleRoute requiredRole="Admin">
            <AdminAuditPage />
          </RoleRoute>
        ),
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
        path: "invoices",
        element: (
          <RoleRoute allowedRoles={["Uploader", "Reviewer", "Admin"]}>
            <InvoiceQueuePage />
          </RoleRoute>
        ),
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
        element: (
          <RoleRoute allowedRoles={["Uploader", "Reviewer", "Admin"]}>
            <InvoiceWorkbenchPage />
          </RoleRoute>
        ),
      },
      {
        path: "*",
        element: <NotFoundPage />,
      },
    ],
  },
];
