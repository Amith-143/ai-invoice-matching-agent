import { Link } from "react-router-dom";
import { FileQuestion } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle, EmptyState } from "@/components/ui";

export function NotFoundPage() {
  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold tracking-tight text-ink">Page not found</h1>
      <Card>
        <CardHeader>
          <CardTitle>404 — Unknown route</CardTitle>
        </CardHeader>
        <CardContent>
          <EmptyState
            title="The requested page does not exist"
            description="Check the URL or use the navigation menu to return to an active module."
            icon={<FileQuestion className="h-5 w-5" />}
            action={
              <Link
                to="/dashboard"
                className="inline-flex h-9 items-center rounded-md bg-slate-900 px-3.5 text-sm font-medium text-white hover:bg-slate-800"
              >
                Return to Dashboard
              </Link>
            }
          />
        </CardContent>
      </Card>
    </div>
  );
}
