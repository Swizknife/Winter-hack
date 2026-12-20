// The pages in live mode, fed real responses captured from the backend (fixture pipeline run).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import live from "../test/fixtures/live_api.json";

const JOB = live.job.id;
const calls: Array<{ method: string; path: string; body?: unknown }> = [];

function reply(body: unknown, status = 200) {
  return new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

beforeEach(() => {
  vi.resetModules();
  vi.stubEnv("VITE_USE_MOCKS", "false");
  calls.length = 0;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const path = url.pathname.replace("/api/v1", "");
    const method = init?.method ?? "GET";
    calls.push({ method, path, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (path === "/sessions") return reply({ ok: true });
    if (path === "/jobs" && method === "GET") return reply(live.list);
    if (path === `/jobs/${JOB}`) return reply(live.job);
    if (path === `/jobs/${JOB}/recipe`) return reply(live.recipe);
    if (path === `/jobs/${JOB}/recipe/versions`) return reply(live.versions);
    if (path === `/jobs/${JOB}/media`) return reply(live.media);
    if (path === `/jobs/${JOB}/answers`) return reply({ ...live.recipe, recipe: { ...live.recipe.recipe, version: 2 }, job: { ...live.job, status: "READY" } });
    return reply({ error: { code: "not_found", message: "nope", retryable: false, details: {}, requestId: "r" } }, 404);
  }));
});

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

async function renderAt(path: string) {
  const { App } = await import("../app/App");
  render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
}

describe("live API mode", () => {
  it("uses the real backend, opening a session first", async () => {
    const { api, useMocks } = await import("./index");
    expect(useMocks).toBe(false);
    const job = await api.getJob(JOB);
    expect(calls[0]).toMatchObject({ method: "POST", path: "/sessions" });
    expect(job.stageProgress.normalize).toBe("done"); // StageInfo objects flattened to states
    expect(job.stageProgress.frames).toBe("done"); // frames_coarse + frames_dense shown as one
  });

  it("maps the contract recipe to the page shapes", async () => {
    const { api } = await import("./index");
    const bundle = await api.getRecipe(JOB);
    const ghee = bundle.recipe.ingredients.find((i) => i.name === "Ghee");
    expect(ghee?.quantity.display).toBe("1 spoonful (approx.)");
    expect(bundle.recipe.id).toBe(live.recipe.recipe.recipeId);
    expect(bundle.recipe.clarifications[0]?.targetId).toBe("i-02");
    expect(bundle.evidence.some((e) => e.type === "transcript" && e.quoteOriginal)).toBe(true);
    expect(bundle.utterances?.length).toBeGreaterThan(0);
  });

  it("renders the review page from real data", async () => {
    await renderAt(`/review/${JOB}`);
    expect(await screen.findAllByText(/Ghee/)).not.toHaveLength(0);
    expect(screen.getByText(/teaspoon, tablespoon/i)).toBeInTheDocument(); // the real open question
  });

  it("renders the recipe and cookbook pages from real data", async () => {
    await renderAt(`/recipes/${JOB}`);
    expect(await screen.findAllByText(/Ghee/)).not.toHaveLength(0);
    cleanup();
    await renderAt("/app");
    expect(await screen.findAllByRole("link")).not.toHaveLength(0);
  });

  it("sends answers in the API's shape, only for open questions", async () => {
    const { api } = await import("./index");
    const bundle = await api.getRecipe(JOB);
    const res = await api.saveAnswers(JOB, {
      expectedVersion: bundle.recipe.version,
      answers: [{ clarificationId: "c-01", choice: "option", optionId: "opt-2" }, { clarificationId: "c-zz", choice: "keep_approximate" }],
      edits: [{ title: "Gajar halwa" }, { stepId: "s-01", instructionEn: "Grate the carrots." }],
      finalize: true,
    });
    const sent = calls.find((c) => c.path.endsWith("/answers"))?.body as Record<string, unknown>;
    expect(sent.answers).toEqual([{ clarificationId: "c-01", choice: "option", optionId: "opt-2", customQuantity: null, text: null }]);
    expect(sent.edits).toEqual([
      { op: "update_title", targetId: null, value: { title: "Gajar halwa" } },
      { op: "update_step", targetId: "s-01", value: { instructionEn: "Grate the carrots." } },
    ]);
    expect(res.job.status).toBe("READY");
    expect(res.bundle.recipe.version).toBe(2);
  });
});
