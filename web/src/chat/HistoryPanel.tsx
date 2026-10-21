import { MessageSquareIcon, Trash2Icon } from "lucide-react";
import { useState, type FC } from "react";
import { cn } from "@/lib/utils";
import { CURRENT_KEY, clearHistory, formatTime, readHistory, removeConversation, type Conversation } from "./history";

function currentId(): string | null {
  try {
    return sessionStorage.getItem(CURRENT_KEY);
  } catch {
    return null;
  }
}

/** 新对话页上显示的历史对话列表；没有历史时不占位。 */
export const HistoryList: FC<{ onSelect: (conversation: Conversation) => void; onChange?: (count: number) => void }> = ({
  onSelect,
  onChange,
}) => {
  const [items, setItems] = useState<Conversation[]>(() => readHistory());
  const current = currentId();

  if (items.length === 0) return null;
  return (
    <section className="flex flex-col gap-1" aria-label="History">
      <h3 className="px-3 pb-1 text-xs font-medium text-muted-foreground">History</h3>
      <ul className="flex flex-col" aria-label="Conversation history">
        {items.map((item) => (
          <li key={item.id} className="group relative">
            <button
              type="button"
              onClick={() => onSelect(item)}
              title={item.title}
              className={cn(
                "flex w-full items-start gap-2 rounded-lg px-3 py-2 pr-9 text-left text-sm hover:bg-accent",
                item.id === current && "bg-accent",
              )}
            >
              <MessageSquareIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
              <span className="min-w-0 flex-1">
                <span className="block truncate">{item.title}</span>
                <span className="block text-xs text-muted-foreground">{formatTime(item.updatedAt)}</span>
              </span>
            </button>
            <button
              type="button"
              aria-label="Delete this conversation"
              title="Delete"
              onClick={() => {
                removeConversation(item.id);
                const next = readHistory();
                setItems(next);
                onChange?.(next.length);
              }}
              className="absolute top-2 right-2 rounded-md p-1 text-muted-foreground opacity-0 hover:bg-background hover:text-foreground focus-visible:opacity-100 group-hover:opacity-100"
            >
              <Trash2Icon className="size-4" />
            </button>
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={() => {
          clearHistory();
          setItems([]);
          onChange?.(0);
        }}
        className="mt-1 self-start rounded-lg px-3 py-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-foreground"
      >
        Clear all history
      </button>
    </section>
  );
};
