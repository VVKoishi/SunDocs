import { SparklesIcon } from "lucide-react";
import type { FC } from "react";
import { cn } from "@/lib/utils";
import { isMac, shortcutLabel } from "./shortcut";
import { sidebar } from "./store";
import { useSidebar } from "./useSidebar";

// 顶栏形态与 Mintlify 的 #search-bar-entry 保持一致：h-9 rounded-xl、1px ring、14px 灰字、12px 半粗体快捷键。
const HEADER =
  "ml-2 h-9 justify-between gap-2 rounded-[12px] pr-3 pl-3.5 bg-background text-sm leading-6 text-[rgb(112,116,115)] ring-1 ring-[rgb(156_163_175/0.3)] hover:ring-[rgb(75_85_99/0.3)] dark:bg-[#0a0d0d] dark:brightness-[1.1] dark:text-white/50 dark:ring-[rgb(75_85_99/0.3)] dark:hover:ring-[rgb(107_114_128/0.3)]";
const FLOATING =
  "fixed right-5 bottom-5 z-[59] h-10 gap-2 rounded-full px-4 bg-background text-sm text-foreground/80 shadow-lg ring-1 ring-border hover:bg-accent hover:text-foreground";

export const AskButton: FC<{ floating?: boolean }> = ({ floating = false }) => {
  const { open } = useSidebar();
  return (
    <button
      type="button"
      aria-label="Ask Assistant"
      aria-pressed={open}
      onClick={() => sidebar.toggle()}
      className={cn(
        "group/ask inline-flex shrink-0 items-center whitespace-nowrap transition-colors",
        floating ? FLOATING : HEADER,
        open && "bg-accent",
      )}
    >
      <span className="flex items-center gap-2">
        <SparklesIcon
          strokeWidth={floating ? 2 : 1.5}
          className={cn("flex-none text-gray-700 dark:text-[rgb(158,163,162)]", floating ? "size-4" : "size-[18px]")}
        />
        <span>Ask Assistant</span>
      </span>
      {!floating && <span className="flex-none text-xs font-semibold max-sm:hidden">{shortcutLabel(isMac())}</span>}
    </button>
  );
};
