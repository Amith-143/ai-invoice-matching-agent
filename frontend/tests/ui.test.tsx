import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it } from "vitest";
import { FoundationPreviewPage } from "@/features/preview/FoundationPreviewPage";
import {
  AlertBanner,
  Button,
  Input,
  Label,
  Pagination,
  SeverityBadge,
  StatusBadge,
  Tooltip,
} from "@/components/ui";

describe("Stage 6B.1 UI foundation primitives and preview", () => {
  it("renders all 9 lifecycle statuses and 3 severities with text labels", () => {
    render(
      <div>
        <StatusBadge status="Uploaded" />
        <StatusBadge status="Extracting" />
        <StatusBadge status="Extraction Failed" />
        <StatusBadge status="Needs Review" />
        <StatusBadge status="Flagged" />
        <StatusBadge status="Matched" />
        <StatusBadge status="Approved" />
        <StatusBadge status="Rejected" />
        <StatusBadge status="Duplicate" />
        <SeverityBadge severity="Blocker" />
        <SeverityBadge severity="Warning" />
        <SeverityBadge severity="Info" />
      </div>,
    );

    for (const label of [
      "Uploaded",
      "Extracting",
      "Extraction Failed",
      "Needs Review",
      "Flagged",
      "Matched",
      "Approved",
      "Rejected",
      "Duplicate",
      "Blocker",
      "Warning",
      "Info",
    ]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
  });

  it("supports button loading/disabled and accessible input validation", async () => {
    const user = userEvent.setup();
    render(
      <div>
        <Button loading>Saving</Button>
        <Label htmlFor="po-field" required>
          PO Reference
        </Label>
        <Input id="po-field" error="PO reference is required." />
        <AlertBanner variant="error" title="Blocked">
          Missing PO prevents approval.
        </AlertBanner>
      </div>,
    );

    const btn = screen.getByRole("button", { name: /saving/i });
    expect(btn).toBeDisabled();
    expect(btn).toHaveAttribute("aria-busy", "true");

    const input = screen.getByLabelText(/po reference/i);
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText("PO reference is required.")).toBeInTheDocument();
    expect(screen.getAllByRole("alert").length).toBeGreaterThanOrEqual(2);

    await user.tab();
    expect(document.activeElement).toBe(input);
  });

  it("renders the foundation preview app, supports interactions, and passes axe accessibility checks", async () => {
    const user = userEvent.setup();
    const { container } = render(<FoundationPreviewPage />);

    expect(
      screen.getByRole("heading", { name: /design system & foundation preview/i }),
    ).toBeInTheDocument();
    expect(screen.getByText("₹1,62,250.00")).toBeInTheDocument();
    expect(screen.getByText("-₹0.50")).toBeInTheDocument();

    // Test interactive GSTIN validation error display
    const gstinInput = screen.getByLabelText(/supplier gstin/i);
    await user.clear(gstinInput);
    await user.type(gstinInput, "INVALID");
    await user.click(screen.getByRole("button", { name: /^validate$/i }));
    expect(screen.getByText(/15-character indian tax format/i)).toBeInTheDocument();

    // Test pagination interaction
    await user.click(screen.getByRole("button", { name: /next page/i }));
    expect(screen.getByText(/page 2 of 3/i)).toBeInTheDocument();

    // Test modal open and Escape close
    const openModalBtn = screen.getByRole("button", { name: /open confirmation modal/i });
    await user.click(openModalBtn);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // Run axe-core WCAG checks on rendered DOM (color-contrast skipped under JSDOM without layout engine)
    const results = await axe.run(container, {
      rules: {
        "color-contrast": { enabled: false },
      },
    });
    expect(results.violations).toEqual([]);
  });

  it("disables pagination boundary buttons properly", () => {
    render(<Pagination page={1} pageSize={10} total={10} onPageChange={() => {}} />);
    expect(screen.getByRole("button", { name: /previous page/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /next page/i })).toBeDisabled();
  });

  it("shows tooltip with aria-describedby on focus and dismisses on Escape", async () => {
    const user = userEvent.setup();
    render(
      <Tooltip content="Matched requires human approval.">
        <button type="button">Help</button>
      </Tooltip>,
    );

    const trigger = screen.getByRole("button", { name: "Help" });
    await user.tab();
    expect(trigger).toHaveFocus();
    const tooltip = screen.getByRole("tooltip");
    expect(tooltip).toHaveTextContent("Matched requires human approval.");
    expect(trigger).toHaveAttribute("aria-describedby", tooltip.id);

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });
});
