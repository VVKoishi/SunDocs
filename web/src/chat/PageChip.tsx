import { FileTextIcon, XIcon } from "lucide-react";
import type { FC } from "react";
import { sidebar } from "./store";
import { useSidebar } from "./useSidebar";

export const PageChip: FC = () => {
  const { page, pageDismissed } = useSidebar();
  if (pageDismissed) return null;
  return (
    <div className="flex px-1">
      <span className="inline-flex max-w-full items-center gap-1.5 rounded-md border bg-background px-2 py-0.5 text-xs text-muted-foreground">
        <FileTextIcon className="size-3.5 shrink-0" />
        <span className="truncate">Current page: {page.title}</span>
        <button
          type="button"
          aria-label="Don't include the current page"
          title="Don't include the current page"
          onClick={() => sidebar.dismissPage()}
          className="-me-1 rounded p-0.5 hover:bg-accent hover:text-foreground"
        >
          <XIcon className="size-3" />
        </button>
      </span>
    </div>
  );
};
