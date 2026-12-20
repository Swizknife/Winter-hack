// VITE_USE_MOCKS=true (default) keeps the in-browser demo data; false talks to the real backend.
import { mockApi } from "../mocks/mockApi";
import { liveApi } from "./liveApi";

export const useMocks = import.meta.env.VITE_USE_MOCKS !== "false";
export const api: typeof mockApi = useMocks ? mockApi : (liveApi as unknown as typeof mockApi);
