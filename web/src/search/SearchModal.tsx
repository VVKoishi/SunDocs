import { DocSearchModal, type DocSearchModalProps } from "@docsearch/react";
import { useEffect, useSyncExternalStore, type FC } from "react";
import { navigateInSite } from "@/chat/navigate";
import { createSearchClient, INDEX_NAME } from "./client";
import { translations } from "./translations";

type SearchState = { open: boolean; initialQuery?: string };

let state: SearchState = { open: false };
const listeners = new Set<() => void>();

function setState(next: SearchState) {
  state = next;
  for (const listener of listeners) listener();
}

export const searchModal = {
  get: () => state,
  subscribe: (listener: () => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  open: (initialQuery?: string) => {
    if (!state.open) setState({ open: true, initialQuery });
  },
  close: () => setState({ open: false }),
};

const searchClient = createSearchClient((...args) => fetch(...args), 300);

const navigator: DocSearchModalProps["navigator"] = {
  navigate: ({ itemUrl }) => navigateInSite(itemUrl),
  navigateNewTab: ({ itemUrl }) => window.open(itemUrl, "_blank", "noopener"),
  navigateNewWindow: ({ itemUrl }) => window.open(itemUrl, "_blank", "noopener"),
};

const HitLink: DocSearchModalProps["hitComponent"] = ({ hit, children }) => (
  <a
    href={hit.url}
    onClick={(event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
      event.preventDefault();
      navigateInSite(hit.url);
    }}
  >
    {children}
  </a>
);

export const SearchModal: FC<{ onAskAi: (prompt: string) => void }> = ({ onAskAi }) => {
  const { open, initialQuery } = useSyncExternalStore(searchModal.subscribe, searchModal.get);
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      searchModal.close();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [open]);
  if (!open) return null;
  return (
    <DocSearchModal
      appId="sundocs"
      apiKey="sundocs"
      indexName={INDEX_NAME}
      askAi={{ assistantId: "sundocs" }}
      interceptAskAiEvent={(message) => {
        searchModal.close();
        onAskAi(message.query);
        return true;
      }}
      onAskAiToggle={() => {}}
      transformSearchClient={() => searchClient}
      initialScrollY={window.scrollY}
      initialQuery={initialQuery}
      onClose={searchModal.close}
      navigator={navigator}
      hitComponent={HitLink}
      translations={translations}
      placeholder="搜索文档"
    />
  );
};
