import { AssistantRuntimeProvider, useLocalRuntime } from "@assistant-ui/react";
import { useEffect, type FC } from "react";
import { createRoot } from "react-dom/client";
import { TooltipProvider } from "@/components/ui/tooltip";
import { createChatAdapter } from "./chat/adapter";
import { resumeHeading } from "./chat/navigate";
import { AskButton } from "./chat/AskButton";
import { persistThread, restoreThread } from "./chat/persist";
import { installAskShortcut } from "./chat/shortcut";
import { chatRuntime } from "./chat/runtime";
import { SelectionButton } from "./chat/SelectionButton";
import { Sidebar } from "./chat/Sidebar";
import { restoreOpen, sidebar } from "./chat/store";
import { useSidebar } from "./chat/useSidebar";
import { ASK_HOST_ID, ensureEntry } from "./entry";
import { installMcpPrompt } from "./mcpPrompt";
import { onRouteChange } from "./mintlify";
import { PortalContainerContext } from "./portal";
import { installSearchIntercept } from "./search/intercept";
import { SearchModal, searchModal } from "./search/SearchModal";
import { createShadowHost } from "./shadow";
import { installSidebarFold } from "./sidebarFold";
import { installSidebarTitles } from "./sidebarTitles";
import { installSectionLinks } from "./sectionLinks";
import { installShareButton } from "./shareButton";
import { TabMenu } from "./TabMenuView";
import { installTabMarks } from "./tabMenu";
import "@docsearch/css";
import "./styles.css";

export type OpenChatOptions = { prompt?: string; quote?: string };

declare global {
  interface Window {
    SunDocs?: { openChat(opts?: OpenChatOptions): void };
  }
}

const adapter = createChatAdapter(() => sidebar.pagePath());

function openChat(opts: OpenChatOptions = {}) {
  sidebar.open();
  const composer = chatRuntime.get()?.thread.composer;
  if (!composer) return;
  if (opts.quote) composer.setQuote({ text: opts.quote, messageId: "page" });
  if (opts.prompt) {
    composer.setText(opts.prompt);
    composer.send();
  }
}

const Fab: FC = () => {
  const { fab, open } = useSidebar();
  return fab && !open ? <AskButton floating /> : null;
};

const App: FC<{ portal: HTMLElement }> = ({ portal }) => {
  const runtime = useLocalRuntime(adapter);
  useEffect(() => {
    chatRuntime.set(runtime);
    restoreThread(runtime);
    const unsubscribe = persistThread(runtime);
    return () => {
      unsubscribe();
      chatRuntime.set(null);
    };
  }, [runtime]);
  return (
    <PortalContainerContext.Provider value={portal}>
      <AssistantRuntimeProvider runtime={runtime}>
        <TooltipProvider>
          <Sidebar />
          <Fab />
          <SelectionButton onAsk={(quote) => openChat({ quote })} />
          <TabMenu />
          <SearchModal />
        </TooltipProvider>
      </AssistantRuntimeProvider>
    </PortalContainerContext.Provider>
  );
};

function renderHeaderButton(parent: Element, before: Node | null): HTMLElement {
  const host = createShadowHost(ASK_HOST_ID, parent, before);
  // 顶栏按钮沿用 Mintlify 的字体（Inter）：宿主上的 `all: initial` 会切断继承，这里行内样式压过 :host 重新接上
  host.host.style.cssText = "display:flex;align-items:center;flex-shrink:0;font-family:inherit;";
  host.mount.style.fontFamily = "inherit";
  createRoot(host.mount).render(<AskButton />);
  return host.host;
}

function boot() {
  const main = createShadowHost("sundocs-root");
  createRoot(main.mount).render(<App portal={main.portal} />);
  window.SunDocs = { openChat };
  installSearchIntercept(searchModal.open);
  installAskShortcut(() => sidebar.toggle());
  installSidebarTitles();
  installSidebarFold();
  installShareButton();
  installSectionLinks();
  installTabMarks();
  installMcpPrompt();
  restoreOpen();
  resumeHeading();

  let scheduled = false;
  const check = () => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      ensureEntry(renderHeaderButton, sidebar.setFab);
    });
  };
  check();
  onRouteChange(check);
  window.addEventListener("resize", check);
  new MutationObserver(check).observe(document.body, { childList: true, subtree: true });
}

if (!document.getElementById("sundocs-root")) boot();
