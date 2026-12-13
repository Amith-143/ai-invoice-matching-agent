import { createBrowserRouter } from "react-router-dom";
import { AppShell } from "@/layouts/AppShell";
import { FoundationPreviewPage } from "@/features/preview/FoundationPreviewPage";

export const router = createBrowserRouter([
  {
    path: "*",
    element: (
      <AppShell>
        <FoundationPreviewPage />
      </AppShell>
    ),
  },
]);
