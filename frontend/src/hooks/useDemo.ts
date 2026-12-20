import { useSyncExternalStore } from "react";
import { subscribeDemo } from "../mocks/mockApi";

let version = 0;
subscribeDemo(() => { version++; });

export function useDemoVersion() {
  return useSyncExternalStore(subscribeDemo, () => version, () => version);
}
