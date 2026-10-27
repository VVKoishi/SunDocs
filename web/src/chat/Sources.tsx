import { useAuiState } from "@assistant-ui/react";
import { LinkIcon } from "lucide-react";
import { useMemo, useState, type FC } from "react";
import { navigateInSite } from "./navigate";

type SourcePart = { type: "source"; id: string; url: string; title?: string; heading?: string };

export const SOURCES_COLLAPSED = 6;

/** 来源很多时（例如引用了好几篇文档）默认只显示前几条，可以展开全部。 */
export const SourceList: FC<{ sources: SourcePart[] }> = ({ sources }) => {
  const [all, setAll] = useState(false);
  if (sources.length === 0) return null;
  const visible = all ? sources : sources.slice(0, SOURCES_COLLAPSED);
  return (
    <div className="mt-3 flex flex-col gap-1 border-t pt-2">
      <span className="text-xs text-muted-foreground">Sources</span>
      {visible.map((source) => (
        <a
          key={source.id}
          href={source.url}
          onClick={(event) => {
            event.preventDefault();
            navigateInSite(source.url, undefined, source.heading);
          }}
          className="inline-flex items-center gap-1.5 text-xs text-foreground/80 hover:text-foreground hover:underline"
        >
          <span className="text-muted-foreground">[{source.id}]</span>
          <LinkIcon className="size-3 shrink-0" />
          <span className="line-clamp-2">{source.title ?? source.url}</span>
        </a>
      ))}
      {sources.length > SOURCES_COLLAPSED && (
        <button
          type="button"
          onClick={() => setAll(!all)}
          className="self-start text-xs text-muted-foreground hover:text-foreground hover:underline"
        >
          {all ? "Show less" : `Show all ${sources.length} sources`}
        </button>
      )}
    </div>
  );
};

export const Sources: FC = () => {
  const content = useAuiState((s) => s.message.content);
  const sources = useMemo(() => content.filter((p) => p.type === "source") as SourcePart[], [content]);
  const running = useAuiState((s) => s.message.status?.type === "running");
  if (running) return null;
  return <SourceList sources={sources} />;
};
