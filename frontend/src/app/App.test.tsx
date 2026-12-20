import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "../app/App";

describe("App shell", () => {
  it("renders the landing page route", () => {
    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>,
    );
    expect(screen.getByRole("heading", { name: /turn a cooking video/i })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /try andaaz se/i }).length).toBeGreaterThan(0);
  });

  it("renders the cookbook app route", () => {
    render(
      <MemoryRouter initialEntries={["/app"]}>
        <App />
      </MemoryRouter>,
    );
    expect(screen.getByRole("heading", { name: /recipes worth keeping/i })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /new recipe/i }).length).toBeGreaterThan(0);
  });

  it("renders the new recipe route", () => {
    render(
      <MemoryRouter initialEntries={["/new"]}>
        <App />
      </MemoryRouter>,
    );
    expect(screen.getByRole("heading", { name: /start with a real cooking video/i })).toBeInTheDocument();
  });
});
