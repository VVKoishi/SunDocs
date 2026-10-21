import type { AssistantRuntime } from "@assistant-ui/react";

let current: AssistantRuntime | null = null;

export const chatRuntime = {
  get: () => current,
  set: (runtime: AssistantRuntime | null) => {
    current = runtime;
  },
};
