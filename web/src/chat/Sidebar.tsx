import { HistoryIcon, Maximize2Icon, Minimize2Icon, PlusIcon, SparklesIcon, XIcon } from "lucide-react";
import { useEffect, useState, type FC, type PointerEvent as ReactPointerEvent } from "react";
import { Thread } from "@/components/assistant-ui/elements/thread.aui";
import { TooltipIconButton } from "@/components/tooltip-icon-button";
import { cn } from "@/lib/utils";
import { DocPicker } from "./DocPicker";
import { startNewChat } from "./persist";
import { ComposerTop } from "./Quote";
import { chatRuntime } from "./runtime";
import { Sources } from "./Sources";
import { UsageLine } from "./usage";
import { Suggestions } from "./SuggestionList";
import { Welcome } from "./Welcome";
import { NARROW_BREAKPOINT, sidebar } from "./store";
import { useSidebar } from "./useSidebar";

/** 回答末尾：来源列表，再加一行使用的模型、token 和耗时。 */
const AnswerFooter: FC = () => (
  <>
    <Sources />
    <UsageLine />
  </>
);

const THREAD_COMPONENTS = { ComposerTop, ComposerLeft: DocPicker, Sources: AnswerFooter, Welcome, Suggestions };

function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(() => window.innerWidth < NARROW_BREAKPOINT);
  useEffect(() => {
    const onResize = () => setNarrow(window.innerWidth < NARROW_BREAKPOINT);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return narrow;
}

function startResize(event: ReactPointerEvent<HTMLDivElement>) {
  event.preventDefault();
  const handle = event.currentTarget;
  handle.setPointerCapture(event.pointerId);
  const onMove = (e: PointerEvent) => sidebar.setWidth(window.innerWidth - e.clientX);
  const onUp = () => {
    handle.removeEventListener("pointermove", onMove);
    handle.removeEventListener("pointerup", onUp);
    document.body.style.userSelect = "";
  };
  document.body.style.userSelect = "none";
  handle.addEventListener("pointermove", onMove);
  handle.addEventListener("pointerup", onUp);
}

export const Sidebar: FC = () => {
  const { open, width } = useSidebar();
  const narrow = useNarrow();
  const [expanded, setExpanded] = useState(false);
  const panelWidth = expanded ? Math.max(width, Math.min(Math.round(window.innerWidth * 0.6), 960)) : width;

  useEffect(() => {
    if (!open) setExpanded(false);
  }, [open]);

  useEffect(() => {
    document.body.style.paddingRight = open && !narrow ? `${panelWidth}px` : "";
    return () => {
      document.body.style.paddingRight = "";
    };
  }, [open, narrow, panelWidth]);

  useEffect(() => {
    const root = document.documentElement;
    if (open && !narrow) root.setAttribute("data-sun-assistant", "open");
    else root.removeAttribute("data-sun-assistant");
    return () => root.removeAttribute("data-sun-assistant");
  }, [open, narrow]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      // 下拉菜单、提示等浮层会先处理 Esc（并 preventDefault），此时只关浮层，不关侧栏
      if (e.key === "Escape" && !e.defaultPrevented) sidebar.close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const newChat = () => {
    const runtime = chatRuntime.get();
    if (runtime) startNewChat(runtime);
  };

  if (!open) return null;
  return (
    <aside
      aria-label="Assistant"
      className={cn(
        "fixed top-0 right-0 z-[60] flex h-dvh flex-col border-l bg-background shadow-xl",
        narrow && "left-0 border-l-0",
      )}
      style={narrow ? undefined : { width: panelWidth }}
    >
      {!narrow && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize"
          onPointerDown={startResize}
          className="absolute top-0 -left-1 z-10 h-full w-2 cursor-col-resize hover:bg-ring/30"
        />
      )}
      <header className="flex h-12 shrink-0 items-center justify-between border-b px-3">
        <span className="flex items-center gap-2 text-base font-medium">
          <SparklesIcon className="size-5" />
          Assistant
        </span>
        <div className="flex items-center gap-1">
          {/* History 和 New chat 是同一个界面：先存下当前对话，回到带历史列表和输入框的新对话页 */}
          <TooltipIconButton tooltip="History" side="bottom" onClick={newChat}>
            <HistoryIcon />
          </TooltipIconButton>
          <TooltipIconButton tooltip="New chat" side="bottom" onClick={newChat}>
            <PlusIcon />
          </TooltipIconButton>
          {!narrow && (
            <TooltipIconButton
              tooltip={expanded ? "Collapse" : "Expand"}
              side="bottom"
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? <Minimize2Icon /> : <Maximize2Icon />}
            </TooltipIconButton>
          )}
          <TooltipIconButton tooltip="Close" side="bottom" onClick={() => sidebar.close()}>
            <XIcon />
          </TooltipIconButton>
        </div>
      </header>
      <div className="min-h-0 flex-1">
        <Thread components={THREAD_COMPONENTS} />
      </div>
    </aside>
  );
};
