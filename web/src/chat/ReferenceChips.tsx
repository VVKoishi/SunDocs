import { FileTextIcon, XIcon } from "lucide-react";
import { useSyncExternalStore, type FC } from "react";
import { references } from "./references";

/** 输入框上方：用 + 引用的文档标签，可逐个删除。 */
export const ReferenceChips: FC = () => {
  const items = useSyncExternalStore(references.subscribe, references.get);
  if (items.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-1.5 px-1">
      {items.map((item) => (
        <span
          key={item.url}
          className="inline-flex max-w-full items-center gap-1.5 rounded-md border bg-background px-2 py-0.5 text-xs text-muted-foreground"
        >
          <FileTextIcon className="size-3.5 shrink-0" />
          <span className="truncate">{item.title}</span>
          <button
            type="button"
            aria-label={`Remove ${item.title}`}
            title="Remove"
            onClick={() => references.remove(item.url)}
            className="-me-1 rounded p-0.5 hover:bg-accent hover:text-foreground"
          >
            <XIcon className="size-3" />
          </button>
        </span>
      ))}
    </div>
  );
};
