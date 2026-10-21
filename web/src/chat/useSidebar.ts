import { useSyncExternalStore } from "react";
import { sidebar, type SidebarState } from "./store";

export function useSidebar(): SidebarState {
  return useSyncExternalStore(sidebar.subscribe, sidebar.get);
}
