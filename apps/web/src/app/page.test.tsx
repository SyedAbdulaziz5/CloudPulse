import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import Home from "./page";

describe("Home", () => {
  it("shows the CloudPulse console heading", () => {
    render(<Home />);
    expect(screen.getByRole("heading", { name: "Cloud operations console" })).toBeInTheDocument();
  });
});
